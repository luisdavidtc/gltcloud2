"""Alta atómica de empresas desde el registro y desde superadmin."""

from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from accounts.models import CustomUser
from platform_admin.models import ConsentimientoAceptado, EmpresaModulo, Modulo, RegistroAuditoria

from .programas import MODALIDADES, MODULOS_POR_PROGRAMA
from .models import AsistenteEmpresa, Empresa, ModalidadComercial, Plan, RegistroEmpresaPendiente, Suscripcion

MOTIVOS_REGISTRO = (
    ('ventas', 'Ventas'),
    ('reparaciones', 'Reparaciones'),
    ('contabilidad', 'Contabilidad'),
)
DEPENDENCIAS_VENTAS = frozenset({'inventario', 'clientes', 'caja'})
MODULOS_ELEGIBLES = frozenset(codigo for codigo, _ in MOTIVOS_REGISTRO)
DIAS_PRUEBA = 30


class IdentidadDuplicada(Exception):
    pass


class ProgramaNoDisponible(Exception):
    pass


def modulos_de_programa(programa):
    if programa in MODALIDADES:
        plantilla = ModalidadComercial.objects.filter(pk=programa).first()
        if not plantilla:
            raise ProgramaNoDisponible
        modulos = list(plantilla.modulos.all())
        if not modulos or any(not m.disponible for m in modulos):
            raise ProgramaNoDisponible
        return modulos
    codigos = MODULOS_POR_PROGRAMA.get(programa)
    if codigos is None:
        raise ProgramaNoDisponible
    modulos = list(Modulo.objects.filter(codigo__in=codigos, disponible=True))
    if len(modulos) != len(codigos):
        raise ProgramaNoDisponible
    return modulos


@transaction.atomic
def asignar_programa_empresa(empresa, programa, actor, *, aplicar=True):
    empresa = Empresa.objects.select_for_update().get(pk=empresa.pk)
    if programa not in MODALIDADES and programa not in MODULOS_POR_PROGRAMA:
        raise ProgramaNoDisponible
    modulos = modulos_de_programa(programa) if aplicar else []
    anterior = empresa.programa
    activados = []
    for modulo in modulos:
        enlace, creado = EmpresaModulo.objects.get_or_create(
            empresa=empresa, modulo=modulo, defaults={'activado_por': actor},
        )
        if creado:
            activados.append(modulo.codigo)
        elif not enlace.activo:
            enlace.activo = True
            enlace.activado_por = actor
            enlace.save(update_fields=['activo', 'activado_por'])
            activados.append(modulo.codigo)
    if anterior != programa:
        empresa.programa = programa
        # Una empresa existente ya tiene sus datos comerciales.
        campos = ['programa']
        if not anterior:
            empresa.configuracion_inicial_completa = True
            campos.append('configuracion_inicial_completa')
        empresa.save(update_fields=campos)
    if anterior != programa or activados:
        RegistroAuditoria.objects.create(
            empresa=empresa, usuario=actor, accion='Asignó un programa a la empresa',
            modelo='tenants.Empresa', objeto_id=str(empresa.pk),
            valor_anterior={'programa': anterior},
            valor_nuevo={'programa': programa, 'modulos_activados': activados},
        )


def modulos_plan_alta(plan):
    codigos = set(plan.modulos.filter(codigo__in=MODULOS_ELEGIBLES).values_list(
        'codigo', flat=True,
    )) if plan else set()
    return codigos | DEPENDENCIAS_VENTAS if 'ventas' in codigos else codigos


@transaction.atomic
def crear_empresa_con_prueba(
    empresa, propietario, password, *, actor=None, plan=None, motivos=(), detalles='', recibir_actualizaciones=False,
    ip=None, versiones_consentimiento=None,
):
    # La fila del plan de prueba serializa ambos flujos de alta en PostgreSQL.
    # Las claves únicas existentes siguen protegiendo NIT y usuario exactos.
    prueba = Plan.objects.select_for_update().get(codigo=Plan.Codigo.PRUEBA)
    if (
        Empresa.objects.filter(nit__iexact=empresa.nit).exists()
        or CustomUser.objects.filter(email__iexact=propietario.email).exists()
        or CustomUser.objects.filter(username__iexact=propietario.username).exists()
    ):
        raise IdentidadDuplicada

    publico = actor is None
    if publico:
        seleccion = set(motivos)
        if not seleccion or not seleccion <= MODULOS_ELEGIBLES or versiones_consentimiento is None:
            raise ValueError('El registro requiere módulos permitidos y consentimiento.')
        plan = prueba
        codigos = seleccion | DEPENDENCIAS_VENTAS if 'ventas' in seleccion else seleccion
        empresa.estado = Empresa.Estado.SUSPENDIDA
    else:
        codigos = modulos_plan_alta(plan)

    if not publico and empresa.programa:
        plan = plan or prueba
        modulos = modulos_de_programa(empresa.programa)
    else:
        modulos = list(Modulo.objects.filter(codigo__in=codigos))
        if len(modulos) != len(codigos):
            raise ValueError('Faltan módulos de alta en el catálogo.')

    empresa.save()
    propietario.empresa = empresa
    propietario.role = CustomUser.Roles.ADMIN
    propietario.es_dueno = True
    propietario.is_active = not publico
    propietario.debe_cambiar_password = not publico
    propietario.set_password(password)
    propietario.save()
    if not publico and empresa.programa:
        AsistenteEmpresa.objects.create(empresa=empresa, actualizado_por=actor)

    if plan is not None:
        ahora = timezone.now()
        dias = DIAS_PRUEBA if plan.codigo == Plan.Codigo.PRUEBA else plan.duracion_prueba_dias
        Suscripcion.objects.create(
            empresa=empresa, plan=plan, estado=Suscripcion.Estado.PRUEBA,
            fecha_inicio=ahora, fecha_fin=ahora + timedelta(days=dias) if dias else None,
            creada_por=actor,
        )

    EmpresaModulo.objects.bulk_create(
        EmpresaModulo(empresa=empresa, modulo=modulo, activado_por=actor)
        for modulo in modulos
    )
    if not publico and empresa.programa in MODALIDADES:
        # La ausencia de este interruptor conserva las listas de precios previas.
        mayorista = Modulo.objects.filter(codigo='mayorista').first()
        if mayorista and mayorista not in modulos:
            EmpresaModulo.objects.create(empresa=empresa, modulo=mayorista, activo=False, activado_por=actor)
    registro = None
    if publico:
        registro = RegistroEmpresaPendiente.objects.create(
            empresa=empresa, propietario=propietario, correo=propietario.email,
            motivos=list(motivos), detalles=detalles, recibir_actualizaciones=recibir_actualizaciones,
        )
        for tipo in (
            ConsentimientoAceptado.Tipo.TERMINOS, ConsentimientoAceptado.Tipo.TRATAMIENTO_DATOS,
        ):
            ConsentimientoAceptado.objects.create(
                empresa=empresa, usuario=propietario, tipo=tipo, direccion_ip=ip,
                version=versiones_consentimiento.get(tipo, ''),
            )

    RegistroAuditoria.objects.create(
        empresa=empresa, usuario=actor or propietario,
        accion=f'Creó la empresa y el usuario administrador "{propietario.username}"'[:120],
        modelo='tenants.Empresa', objeto_id=str(empresa.pk),
        valor_nuevo={'origen': 'autoregistro' if publico else 'superadmin'},
    )
    return registro

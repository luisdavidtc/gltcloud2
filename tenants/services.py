"""Alta atómica de empresas desde el registro y desde superadmin."""

from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from accounts.models import CustomUser
from platform_admin.models import ConsentimientoAceptado, EmpresaModulo, Modulo, RegistroAuditoria

from .programas import Programa
from .models import Empresa, Plan, RegistroEmpresaPendiente, Suscripcion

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
    elif empresa.programa == Programa.GASTRONOMIA:
        from core.modulos import DEPENDENCIAS_GASTRONOMIA

        plan = prueba
        codigos = DEPENDENCIAS_GASTRONOMIA | {'gastronomia', 'clientes'}
    else:
        codigos = modulos_plan_alta(plan)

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

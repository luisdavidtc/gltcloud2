from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.http import Http404
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_http_methods

from company.models import Company
from core.modulos import empresa_tiene_modulo
from platform_admin.models import RegistroAuditoria
from security.privilegios import es_dueno

from .models import AsistenteEmpresa, Empresa
from .onboarding_forms import DatosEmpresaForm, FechaCorteForm, MesasInicialesForm
from .onboarding_pasos import enlaces_disponibles, pasos


def acceso(request):
    return bool(request.empresa and es_dueno(request))


def estado_inicial(empresa):
    return AsistenteEmpresa.objects.filter(empresa=empresa).first()


def guardar_datos(form, empresa):
    datos = form.save()
    empresa.nombre_comercial = datos.nombre_comercial
    empresa.razon_social = datos.razon_social
    empresa.direccion = datos.direccion
    empresa.pais = datos.pais
    empresa.departamento = datos.departamento
    empresa.ciudad = datos.municipio
    empresa.telefono = datos.telefono
    empresa.email = datos.correo
    empresa.moneda = datos.moneda
    empresa.save(update_fields=[
        'nombre_comercial', 'razon_social', 'direccion', 'pais', 'departamento', 'ciudad',
        'telefono', 'email', 'moneda',
    ])


def crear_mesas(empresa, datos):
    from gastronomia.models import MesaSalon, ZonaSalon

    zona, _ = ZonaSalon.objects.get_or_create(empresa=empresa, nombre=datos['zona'])
    creadas = 0
    for numero in range(1, datos['cantidad'] + 1):
        _, creada = MesaSalon.objects.get_or_create(
            zona=zona, nombre=f'Mesa {numero}', defaults={'capacidad': datos['capacidad']},
        )
        creadas += creada
    return creadas


def registrar(request, estado, accion, paso, **detalle):
    estado.actualizado_por = request.user
    estado.save()
    RegistroAuditoria.objects.create(
        empresa=estado.empresa, usuario=request.user, accion=accion,
        modelo='tenants.AsistenteEmpresa', objeto_id=str(estado.pk),
        valor_nuevo={'paso': paso, 'estado': estado.estado, **detalle},
    )


def visitar(clave):
    return redirect(reverse('company:onboarding') + '?paso=' + clave)


@login_required
@require_http_methods(['GET', 'POST'])
def asistente(request):
    if not acceso(request):
        raise PermissionDenied
    if request.method == 'POST':
        if request.POST.get('empresa') != str(request.empresa.pk):
            raise PermissionDenied
        with transaction.atomic():
            empresa = Empresa.objects.select_for_update().get(pk=request.empresa.pk)
            estado, _ = AsistenteEmpresa.objects.get_or_create(
                empresa=empresa, defaults={'estado': AsistenteEmpresa.Estado.COMPLETADO, 'anterior_al_asistente': True},
            )
            return mostrar(request, empresa, estado)
    return mostrar(request, request.empresa, estado_inicial(request.empresa))


def mostrar(request, empresa, estado):
    definiciones = pasos(empresa)
    claves = [paso.clave for paso in definiciones]
    accion = request.POST.get('accion')
    if not estado or estado.anterior_al_asistente:
        if accion != 'reabrir':
            return render(request, 'company/onboarding.html', {'legacy': True})
        estado.anterior_al_asistente = False
        estado.estado = AsistenteEmpresa.Estado.PROGRESO
        estado.paso = 'empresa'
        registrar(request, estado, 'Abrió la configuración inicial', 'empresa')
        return visitar('empresa')

    solicitada = request.GET.get('paso') or estado.paso
    if solicitada not in claves:
        solicitada = next((clave for clave in claves if clave not in estado.completados and clave not in estado.omitidos), 'final')
    if 'empresa' not in estado.completados:
        solicitada = 'empresa'
    indice = claves.index(solicitada)
    paso = definiciones[indice]
    form = None
    mensaje = ''
    if paso.clave == 'empresa':
        company = Company.para_empresa(empresa)
        form = DatosEmpresaForm(
            request.POST if accion == 'guardar' else None, instance=company, nit_asignado=empresa.nit,
            initial={'departamento': company.departamento or empresa.departamento,
                     'municipio': company.municipio or empresa.ciudad, 'moneda': company.moneda or empresa.moneda},
        )
    elif paso.clave == 'saldos':
        form = FechaCorteForm(request.POST if accion == 'fecha' else None, initial={'fecha_corte': estado.fecha_corte})
    elif paso.clave == 'restaurante' and empresa_tiene_modulo(empresa, 'gastronomia'):
        form = MesasInicialesForm(request.POST if accion == 'mesas' else None,
                                   initial={'zona': 'Salón', 'cantidad': 12, 'capacidad': 4})

    if accion == 'finalizar' and paso.clave == 'final':
        if estado.finalizado:
            return redirect('dashboard:index')
        estado.estado = AsistenteEmpresa.Estado.COMPLETADO
        estado.finalizado = timezone.now()
        estado.paso = 'final'
        registrar(request, estado, 'Finalizó la configuración inicial', paso.clave)
        return redirect('dashboard:index')
    if accion == 'fecha' and paso.clave == 'saldos':
        if form.is_valid():
            from company.models import MigracionEmpresa
            from company.migraciones_campos import T

            fecha = form.cleaned_data['fecha_corte']
            if estado.fecha_corte and fecha != estado.fecha_corte and MigracionEmpresa.objects.filter(
                empresa=empresa, fecha_corte=estado.fecha_corte,
                tipo__in=(T.COBRAR, T.PAGAR, T.TESORERIA),
            ).exists():
                form.add_error('fecha_corte', 'Ya existe un lote con esta fecha. Conserva la fecha de corte para los otros bloques.')
            else:
                estado.fecha_corte = fecha
                registrar(request, estado, 'Guardó la fecha de corte inicial', paso.clave, fecha=fecha.isoformat())
                return visitar('saldos')
    elif accion == 'mesas' and paso.clave == 'restaurante' and form is not None:
        if form.is_valid():
            cantidad = crear_mesas(empresa, form.cleaned_data)
            registrar(request, estado, 'Creó mesas desde la configuración inicial', paso.clave, cantidad=cantidad)
            mensaje = f'Mesas nuevas: {cantidad}. Las mesas que ya existían se conservaron.'
    elif accion in ('guardar', 'saltar') and paso.clave != 'final':
        if paso.clave == 'empresa':
            if accion != 'guardar':
                raise PermissionDenied
            if not form.is_valid():
                return contexto(request, estado, definiciones, indice, form)
            guardar_datos(form, empresa)
        destino = claves[indice + 1]
        guardado, descartado = (estado.completados, estado.omitidos) if accion == 'guardar' else (
            estado.omitidos, estado.completados,
        )
        if paso.clave not in guardado:
            guardado.append(paso.clave)
        if paso.clave in descartado:
            descartado.remove(paso.clave)
        if estado.estado != AsistenteEmpresa.Estado.COMPLETADO:
            estado.estado = AsistenteEmpresa.Estado.PROGRESO
        estado.paso = destino
        registrar(request, estado, 'Guardó un paso' if accion == 'guardar' else 'Omitió un paso', paso.clave)
        return visitar(destino)
    elif accion:
        raise Http404
    return contexto(request, estado, definiciones, indice, form, mensaje)


def contexto(request, estado, definiciones, indice, form, mensaje=''):
    paso = definiciones[indice]
    fila = [(item, 'Listo' if item.clave in estado.completados else
             'Omitido' if item.clave in estado.omitidos else 'Pendiente') for item in definiciones[:-1]]
    return render(request, 'company/onboarding.html', {
        'paso': paso, 'fila': fila, 'form': form, 'mensaje': mensaje,
        'enlaces': enlaces_disponibles(paso, estado.empresa), 'fecha_corte': estado.fecha_corte,
        'anterior': definiciones[indice - 1] if indice else None, 'numero': indice + 1,
        'total': len(definiciones), 'obligatorio_listo': 'empresa' in estado.completados,
    })

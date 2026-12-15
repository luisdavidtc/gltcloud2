from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_safe

from platform_admin.decorators import superadmin_required
from platform_admin.models import RegistroAuditoria
from security.privilegios import tiene_permiso

from .models import Empresa, Licencia, SolicitudServicio
from .saas_services import auditar, dias_aviso, gestionar_licencia, licencia_de, responder, usuarios_locales


class SolicitudForm(forms.ModelForm):
    class Meta:
        model = SolicitudServicio
        fields = ('tipo', 'detalle')
        widgets = {'detalle': forms.Textarea(attrs={'rows': 3})}


class RespuestaForm(forms.ModelForm):
    class Meta:
        model = SolicitudServicio
        fields = ('estado', 'respuesta')

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['respuesta'].required = True
        self.fields['estado'].choices = SolicitudServicio.Estado.choices[1:]


class LicenciaForm(forms.Form):
    accion = forms.ChoiceField(choices=[
        ('emitir', 'Emitir'), ('activar', 'Activar'), ('renovar', 'Renovar'),
        ('suspender', 'Suspender'), ('revocar', 'Revocar'),
    ], label='Operación')
    tipo = forms.ChoiceField(choices=Licencia.Tipo.choices, required=False)
    vence = forms.DateTimeField(widget=forms.DateTimeInput(attrs={'type': 'datetime-local'}), required=False)
    dias_gracia = forms.IntegerField(min_value=0, max_value=90, required=False)
    condiciones = forms.CharField(widget=forms.Textarea(attrs={'rows': 3}), max_length=2000, required=False)
    confirmar = forms.BooleanField(label='Confirmo la suspensión o revocación', required=False)

    def clean(self):
        datos = super().clean()
        if datos.get('accion') == 'emitir' and not datos.get('tipo'):
            self.add_error('tipo', 'Selecciona el tipo de licencia.')
        if datos.get('accion') in ('suspender', 'revocar') and not datos.get('confirmar'):
            self.add_error('confirmar', 'Confirma antes de restringir el acceso.')
        return datos


def empresa_autorizada(request, permiso):
    empresa = getattr(request, 'empresa', None)
    if not empresa or not tiene_permiso(request, permiso):
        raise PermissionDenied
    return empresa


@login_required
@never_cache
@require_safe
def licencia(request):
    empresa = empresa_autorizada(request, 'saas.licencia')
    registro = licencia_de(empresa)
    historial = RegistroAuditoria.objects.filter(empresa=empresa, modelo='tenants.Licencia').select_related('usuario')
    return render(request, 'company/saas_licencia.html', {
        'licencia': registro, 'suscripcion': empresa.suscripciones.select_related('plan').first(),
        'historial': Paginator(historial, 20).get_page(request.GET.get('pagina')),
    })


@login_required
@never_cache
@require_http_methods(['GET', 'HEAD', 'POST'])
def plan(request):
    empresa = empresa_autorizada(request, 'saas.plan')
    puede_solicitar = tiene_permiso(request, 'saas.solicitar')
    form = SolicitudForm(request.POST if request.method == 'POST' else None)
    if request.method == 'POST':
        if not puede_solicitar or request.POST.get('empresa') != str(empresa.pk):
            raise PermissionDenied
        if form.is_valid():
            with transaction.atomic():
                solicitud = form.save(commit=False)
                solicitud.empresa = empresa
                solicitud.solicitante = request.user
                solicitud.save()
                auditar(request, solicitud, 'Creó solicitud de servicio', nuevo={'tipo': solicitud.tipo})
            messages.success(request, 'Solicitud registrada.')
            return redirect('tenants:saas_plan')
    historial = SolicitudServicio.objects.filter(empresa=empresa).order_by('-creada', '-pk')
    suscripcion = empresa.suscripciones.select_related('plan').first()
    usados, limite = usuarios_locales(empresa, suscripcion)
    return render(request, 'company/saas_plan.html', {
        'suscripcion': suscripcion, 'form': form, 'usuarios_usados': usados, 'limite_usuarios': limite,
        'sucursales_usadas': empresa.sucursales.count(),
        'puede_solicitar': puede_solicitar, 'modulos': empresa.modulos_activos.filter(activo=True).select_related('modulo'),
        'solicitudes': Paginator(historial, 20).get_page(request.GET.get('pagina')),
    })


@superadmin_required
@require_http_methods(['GET', 'HEAD', 'POST'])
def administrar_licencia(request, pk):
    empresa = get_object_or_404(Empresa, pk=pk)
    form = LicenciaForm(request.POST if request.method == 'POST' else None)
    if request.method == 'POST' and form.is_valid():
        try:
            gestionar_licencia(request, empresa, form.cleaned_data)
        except ValueError as exc:
            form.add_error(None, str(exc))
        else:
            messages.success(request, 'Licencia actualizada.')
            return redirect('platform_admin:saas_licencia', pk=empresa.pk)
    return render(request, 'platform_admin/saas_licencia.html', {
        'empresa': empresa, 'licencia': licencia_de(empresa), 'form': form,
    })


@superadmin_required
@require_http_methods(['GET', 'HEAD', 'POST'])
def administrar_solicitudes(request, pk):
    empresa = get_object_or_404(Empresa, pk=pk)
    solicitudes = SolicitudServicio.objects.filter(empresa=empresa).select_related('solicitante').order_by('-creada', '-pk')
    seleccionada = None
    form = None
    if request.method == 'POST':
        clave = forms.IntegerField(min_value=1, max_value=2**63 - 1)
        try:
            numero = clave.clean(request.POST.get('solicitud'))
        except forms.ValidationError:
            raise PermissionDenied
        seleccionada = get_object_or_404(solicitudes, pk=numero)
        form = RespuestaForm(request.POST, instance=seleccionada)
        if form.is_valid():
            try:
                responder(request, seleccionada.pk, form.cleaned_data)
            except ValueError as exc:
                form.add_error(None, str(exc))
            else:
                return redirect('platform_admin:saas_solicitudes', pk=empresa.pk)
    return render(request, 'platform_admin/saas_solicitudes.html', {
        'empresa': empresa, 'solicitudes': Paginator(solicitudes, 20).get_page(request.GET.get('pagina')),
        'seleccionada': seleccionada, 'form': form or RespuestaForm(),
    })


@login_required
@require_safe
def exportaciones(request):
    from core.modulos import empresa_tiene_modulo

    empresa = empresa_autorizada(request, 'saas.exportar')
    if request.modo_soporte:
        raise PermissionDenied
    return render(request, 'company/saas_exportaciones.html', {
        'catalogo_disponible': empresa_tiene_modulo(empresa, 'inventario'),
    })


class AvisoLicenciaForm(forms.Form):
    dias = forms.IntegerField(
        label='Días de anticipación para el aviso de vencimiento', min_value=0, max_value=90, required=False,
        help_text='Deja vacío para heredar el valor de la matriz o plataforma. Usa 0 para desactivar este aviso.',
    )


@login_required
@never_cache
@require_http_methods(['GET', 'HEAD', 'POST'])
def variables(request):
    empresa = empresa_autorizada(request, 'saas.variables')
    if request.modo_soporte:
        raise PermissionDenied
    form = AvisoLicenciaForm(request.POST if request.method == 'POST' else None,
                            initial={'dias': empresa.dias_aviso_licencia})
    if request.method == 'POST':
        if request.POST.get('empresa') != str(empresa.pk):
            raise PermissionDenied
        if form.is_valid():
            with transaction.atomic():
                empresa = Empresa.objects.select_for_update().get(pk=empresa.pk)
                anterior = empresa.dias_aviso_licencia
                nuevo = form.cleaned_data['dias']
                if anterior != nuevo:
                    empresa.dias_aviso_licencia = nuevo
                    empresa.save(update_fields=['dias_aviso_licencia'])
                    RegistroAuditoria.objects.create(
                        empresa=empresa, usuario=request.user, modelo='tenants.Empresa', objeto_id=str(empresa.pk),
                        accion='Cambió el aviso de licencia SaaS', valor_anterior={'dias': anterior},
                        valor_nuevo={'dias': nuevo},
                    )
            messages.success(request, 'Preferencia de aviso guardada.')
            return redirect('tenants:saas_variables')
    valor, origen = dias_aviso(empresa)
    historial = RegistroAuditoria.objects.filter(
        empresa=empresa, modelo='tenants.Empresa', objeto_id=str(empresa.pk),
        accion='Cambió el aviso de licencia SaaS',
    ).select_related('usuario').order_by('-fecha_hora', '-pk')[:10]
    return render(request, 'company/saas_variables.html', {
        'form': form, 'valor': valor, 'origen': origen, 'historial': historial,
        'seccion_activa': 'configuracion_empresa',
    })

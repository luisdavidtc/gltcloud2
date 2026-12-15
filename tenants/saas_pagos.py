import os
from decimal import Decimal

from cryptography.fernet import Fernet, InvalidToken
from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db import transaction
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_safe

from platform_admin.decorators import superadmin_required

from .models import Empresa, PagoSuscripcion
from .saas_services import auditar
from .saas_views import empresa_autorizada


def cifrador():
    clave = os.environ.get('SAAS_PAGOS_CLAVE')
    if clave:
        try:
            return Fernet(clave)
        except (TypeError, ValueError):
            return None
    return None


class PagoForm(forms.Form):
    medio = forms.ChoiceField(choices=PagoSuscripcion.Medio.choices)
    referencia = forms.CharField(max_length=80)
    valor_cop = forms.DecimalField(label='Valor pagado (COP)', max_digits=14, decimal_places=2, min_value=Decimal('0.01'))
    comprobante = forms.FileField(widget=forms.ClearableFileInput(attrs={'accept': 'application/pdf,image/png,image/jpeg'}))

    def clean_referencia(self):
        return ' '.join(self.cleaned_data['referencia'].split()).upper()

    def clean_comprobante(self):
        archivo = self.cleaned_data['comprobante']
        if archivo.size > 2 * 1024 * 1024:
            raise forms.ValidationError('El comprobante debe pesar máximo 2 MB.')
        datos = archivo.read()
        formatos = ((b'%PDF-', 'pdf'), (b'\x89PNG\r\n\x1a\n', 'png'), (b'\xff\xd8\xff', 'jpg'))
        for cabecera, tipo in formatos:
            if datos.startswith(cabecera):
                return datos, tipo
        raise forms.ValidationError('Adjunta un PDF, PNG o JPEG válido.')


class RevisionForm(forms.Form):
    estado = forms.ChoiceField(choices=PagoSuscripcion.Estado.choices[1:])
    observacion = forms.CharField(max_length=300, label='Nota de conciliación o motivo del rechazo')


@login_required
@never_cache
@require_http_methods(['GET', 'HEAD', 'POST'])
def pagos(request):
    empresa = empresa_autorizada(request, 'saas.pagos')
    if request.modo_soporte:
        raise PermissionDenied
    cifrado = cifrador()
    form = PagoForm(request.POST, request.FILES) if request.method == 'POST' else PagoForm()
    if request.method == 'POST':
        if not cifrado or request.POST.get('empresa') != str(empresa.pk):
            raise PermissionDenied
        if form.is_valid():
            with transaction.atomic():
                Empresa.objects.select_for_update().get(pk=empresa.pk)
                contrato = empresa.suscripciones.order_by('-fecha_creacion', '-pk').first()
                if not contrato:
                    form.add_error(None, 'La empresa debe tener una suscripción.')
                else:
                    datos = form.cleaned_data
                    adjunto, tipo = datos['comprobante']
                    pago, creado = PagoSuscripcion.objects.get_or_create(
                        empresa=empresa, medio=datos['medio'], referencia=datos['referencia'],
                        defaults={'suscripcion': contrato, 'registrado_por': request.user,
                                  'valor_cop': datos['valor_cop'], 'comprobante': cifrado.encrypt(adjunto),
                                  'tipo_comprobante': tipo},
                    )
                    if creado:
                        auditar(request, pago, 'Registró comprobante de suscripción', nuevo={'valor_cop': str(pago.valor_cop)})
                    messages.success(request, 'Comprobante registrado.' if creado else 'La referencia ya está registrada.')
                    return redirect('tenants:saas_pagos')
    historial = PagoSuscripcion.objects.filter(empresa=empresa).defer('comprobante').order_by('-creado', '-pk')
    return render(request, 'company/saas_pagos.html', {
        'form': form, 'disponible': bool(cifrado), 'pagos': Paginator(historial, 20).get_page(request.GET.get('pagina')),
    })


@superadmin_required
@never_cache
@require_http_methods(['GET', 'HEAD', 'POST'])
def conciliacion(request, pk):
    empresa = get_object_or_404(Empresa, pk=pk)
    registros = PagoSuscripcion.objects.filter(empresa=empresa).defer('comprobante').order_by('-creado', '-pk')
    form = RevisionForm(request.POST if request.method == 'POST' else None)
    if request.method == 'POST' and form.is_valid():
        try:
            numero = forms.IntegerField(min_value=1, max_value=2**63 - 1).clean(request.POST.get('pago'))
        except forms.ValidationError:
            raise Http404
        with transaction.atomic():
            pago = get_object_or_404(registros.select_for_update(), pk=numero)
            if pago.estado != PagoSuscripcion.Estado.PENDIENTE:
                messages.info(request, 'El pago ya fue revisado.')
            else:
                pago.estado = form.cleaned_data['estado']
                pago.observacion = form.cleaned_data['observacion']
                pago.revisado = timezone.now()
                pago.revisado_por = request.user
                pago.save(update_fields=['estado', 'observacion', 'revisado', 'revisado_por'])
                auditar(request, pago, 'Concilió comprobante de suscripción',
                        {'estado': PagoSuscripcion.Estado.PENDIENTE}, {'estado': pago.estado})
            return redirect('platform_admin:saas_pagos', pk=empresa.pk)
    return render(request, 'platform_admin/saas_pagos.html', {
        'empresa': empresa, 'form': form, 'pagos': Paginator(registros, 20).get_page(request.GET.get('pagina')),
    })


@superadmin_required
@never_cache
@require_safe
def comprobante(request, pk, pago_pk):
    pago = get_object_or_404(PagoSuscripcion, empresa_id=pk, pk=pago_pk)
    cifrado = cifrador()
    if not cifrado:
        raise Http404
    try:
        datos = cifrado.decrypt(bytes(pago.comprobante))
    except InvalidToken:
        raise Http404
    auditar(request, pago, 'Descargó comprobante de suscripción')
    respuesta = HttpResponse(datos, content_type='application/octet-stream')
    respuesta['Content-Disposition'] = f'attachment; filename="comprobante.{pago.tipo_comprobante}"'
    respuesta['X-Content-Type-Options'] = 'nosniff'
    return respuesta

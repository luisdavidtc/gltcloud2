from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, transaction
from django.http import HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_http_methods, require_POST

from accounts.decorators import admin_required
from core.modulos import requiere_modulo

from .models import ResponsablePOS
from .tenant_utils import obtener_empresa_actual


class ResponsableForm(forms.Form):
    nombre = forms.CharField(
        label='Nombre del vendedor', max_length=120,
        widget=forms.TextInput(attrs={'class': 'form-control', 'autocomplete': 'off'}),
    )

    def clean_nombre(self):
        nombre = ' '.join(self.cleaned_data['nombre'].split()).upper()
        self.fields['nombre'].run_validators(nombre)
        return nombre


def _responsables_empresa(request):
    empresa = obtener_empresa_actual(request)
    if empresa is None:
        raise PermissionDenied('Selecciona una empresa activa.')
    return ResponsablePOS.objects.filter(empresa=empresa), empresa


@login_required
@admin_required
@requiere_modulo('ventas')
@require_http_methods(['GET', 'HEAD', 'POST'])
def responsables(request):
    listado, empresa = _responsables_empresa(request)
    form = ResponsableForm(request.POST if request.method == 'POST' else None)
    if form.is_valid():
        nombre = form.cleaned_data['nombre']
        nombres = listado.values_list('nombre', flat=True)
        ya_existe = any(otro.upper() == nombre for otro in nombres.iterator())
        if not ya_existe:
            try:
                with transaction.atomic():
                    ResponsablePOS.objects.create(empresa=empresa, nombre=nombre)
            except IntegrityError:
                if not listado.filter(nombre__iexact=nombre).exists():
                    raise
            else:
                messages.success(request, 'Responsable registrado.')
                return redirect(reverse('accounts:user_list') + '?tab=responsables')
        form.add_error('nombre', 'Ya existe un responsable con ese nombre. Puedes reactivarlo en la lista.')
    return render(request, 'accounts/user_list.html', {
        'form': form, 'responsables': listado, 'tab_responsables': True,
    })


@login_required
@admin_required
@requiere_modulo('ventas')
@require_POST
def responsable_estado(request, pk):
    listado, _ = _responsables_empresa(request)
    responsable = get_object_or_404(listado, pk=pk)
    accion = request.POST.get('accion')
    if accion not in ('activar', 'desactivar'):
        return HttpResponseBadRequest('Acción inválida.')
    responsable.activo = accion == 'activar'
    responsable.save(update_fields=['activo'])
    messages.success(request, 'Estado del responsable actualizado.')
    return redirect(reverse('accounts:user_list') + '?tab=responsables')

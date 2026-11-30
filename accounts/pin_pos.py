"""PIN maestro del dueño para autorizaciones del POS."""

import re

from django import forms
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.contrib.auth.hashers import BCryptSHA256PasswordHasher
from django.core.exceptions import PermissionDenied
from django.shortcuts import redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_http_methods

from security.privilegios import es_dueno

PATRON_PIN = r'[0-9]{4}'


def es_dueno_pos(request):
    return request.user.es_dueno and es_dueno(request)


def dueno_del_pin(empresa):
    """La caja de una sucursal comparte el PIN del dueño de la matriz."""
    dueños = get_user_model().objects.filter(role='admin', es_dueno=True, is_active=True)
    matriz_id = empresa.empresa_principal_id
    if matriz_id:
        dueño = dueños.filter(empresa_id=matriz_id).order_by('pk').first()
        if dueño:
            return dueño
    return dueños.filter(empresa=empresa).order_by('pk').first()


class PinPosForm(forms.Form):
    contrasena = forms.CharField(
        label='Contraseña actual', strip=False,
        widget=forms.PasswordInput(attrs={'class': 'form-control', 'autocomplete': 'current-password'}),
    )
    pin = forms.RegexField(
        label='Nuevo PIN', regex=rf'^{PATRON_PIN}\Z', strip=False, max_length=4,
        error_messages={'invalid': 'El PIN debe tener exactamente cuatro dígitos.'},
        widget=forms.PasswordInput(attrs={
            'class': 'form-control', 'inputmode': 'numeric', 'pattern': PATRON_PIN,
            'autocomplete': 'new-password',
        }),
    )
    confirmar_pin = forms.CharField(
        label='Confirma el PIN', strip=False, max_length=4,
        widget=forms.PasswordInput(attrs={
            'class': 'form-control', 'inputmode': 'numeric', 'pattern': PATRON_PIN,
            'autocomplete': 'new-password',
        }),
    )

    def __init__(self, *args, usuario, **kwargs):
        super().__init__(*args, **kwargs)
        self.usuario = usuario

    def clean(self):
        datos = super().clean()
        if 'contrasena' in datos and not self.usuario.check_password(datos['contrasena']):
            self.add_error('contrasena', 'La contraseña actual es incorrecta.')
        if 'pin' in datos and 'confirmar_pin' in datos and datos['pin'] != datos['confirmar_pin']:
            self.add_error('confirmar_pin', 'Los PIN deben coincidir.')
        return datos


def pin_valido(pin, dueño):
    if not dueño or not dueño.pin_pos_hash or not isinstance(pin, str) or not re.fullmatch(PATRON_PIN, pin):
        return False
    return BCryptSHA256PasswordHasher().verify(pin, dueño.pin_pos_hash)


@sensitive_post_parameters('contrasena', 'pin', 'confirmar_pin')
@login_required
@never_cache
@require_http_methods(['GET', 'POST'])
def seguridad_pin(request):
    if not es_dueno_pos(request):
        raise PermissionDenied
    form = PinPosForm(request.POST if request.method == 'POST' else None, usuario=request.user)
    if request.method == 'POST' and form.is_valid():
        hasher = BCryptSHA256PasswordHasher()
        request.user.pin_pos_hash = hasher.encode(form.cleaned_data['pin'], hasher.salt())
        request.user.save(update_fields=['pin_pos_hash'])
        messages.success(request, 'PIN del POS actualizado.')
        return redirect('accounts:seguridad_pin_pos')
    return render(request, 'accounts/pin_pos.html', {
        'form': form, 'seccion_activa': 'configuracion_empresa',
    })

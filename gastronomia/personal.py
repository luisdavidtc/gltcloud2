from secrets import randbelow, token_urlsafe

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods

from accounts.models import CustomUser
from core.modulos import requiere_modulo
from platform_admin.models import RegistroAuditoria
from security.privilegios import es_dueno
from tenants.saas_services import guardar_usuario_local

from .models import AccesoCobroSalon


class AltaMeseroForm(forms.Form):
    nombre = forms.CharField(label='Nombre completo', max_length=150, widget=forms.TextInput(attrs={
        'class': 'form-control', 'autocomplete': 'off', 'placeholder': 'Ej. Carlos García',
    }))


def clave_temporal(usuario):
    while True:
        clave = f'{token_urlsafe(12)}-7'
        try:
            validate_password(clave, user=usuario)
        except ValidationError:
            continue
        return clave


@login_required
@requiere_modulo('gastronomia')
@never_cache
@require_http_methods(['GET', 'POST'])
def personal(request):
    empresa = request.empresa
    if empresa is None or not es_dueno(request) or getattr(request, 'modo_soporte', False):
        raise PermissionDenied
    meseros = CustomUser.objects.filter(empresa=empresa, role=CustomUser.Roles.MESERO, is_superuser=False)
    form = AltaMeseroForm()
    acceso = None
    if request.method == 'POST':
        permiso_pk = request.POST.get('permiso_cobro')
        if permiso_pk:
            if not permiso_pk.isascii() or not permiso_pk.isdecimal() or len(permiso_pk) > 18:
                raise PermissionDenied
            usuario_permiso = get_object_or_404(meseros.filter(is_active=True), pk=permiso_pk)
            AccesoCobroSalon.objects.update_or_create(
                empresa=empresa, usuario=usuario_permiso,
                defaults={'puede_cobrar': request.POST.get('puede_cobrar') == 'on'},
            )
            RegistroAuditoria.objects.create(
                empresa=empresa, usuario=request.user, modelo='gastronomia.AccesoCobroSalon',
                accion='Actualizó permiso individual para cobrar cuentas', objeto_id=str(usuario_permiso.pk),
            )
            messages.success(request, 'Permiso de cobro actualizado.')
            return redirect('gastronomia:personal')
        reiniciar = request.POST.get('reiniciar')
        if reiniciar:
            if not reiniciar.isascii() or not reiniciar.isdecimal() or len(reiniciar) > 18:
                raise PermissionDenied
            usuario = get_object_or_404(meseros.filter(is_active=True), pk=reiniciar)
        else:
            form = AltaMeseroForm(request.POST)
            usuario = None
            if form.is_valid():
                usuario = CustomUser(
                    username=f'user-{randbelow(1_000_000):06d}', first_name=form.cleaned_data['nombre'],
                    empresa=empresa, role=CustomUser.Roles.MESERO,
                )
        if usuario is not None:
            clave = clave_temporal(usuario)
            usuario.set_password(clave)
            usuario.debe_cambiar_password = True
            try:
                with transaction.atomic():
                    if reiniciar:
                        usuario.save(update_fields=['password', 'debe_cambiar_password'])
                    else:
                        guardar_usuario_local(usuario)
                    RegistroAuditoria.objects.create(
                        empresa=empresa, usuario=request.user, modelo='accounts.CustomUser',
                        accion='Restableció acceso de mesero' if reiniciar else 'Creó acceso de mesero',
                        objeto_id=str(usuario.pk),
                    )
            except ValueError as exc:
                form.add_error(None, str(exc))
            except IntegrityError:
                messages.error(request, 'No se pudo guardar el acceso. Intenta de nuevo.')
            else:
                acceso = {'usuario': usuario.username, 'clave': clave}
                form = AltaMeseroForm()
    return render(request, 'gastronomia/personal.html', {
        'form': form, 'meseros': meseros.order_by('first_name', 'pk'),
        'permisos_cobro': list(AccesoCobroSalon.objects.filter(empresa=empresa, puede_cobrar=True).values_list('usuario_id', flat=True)),
        'acceso': acceso, 'seccion_activa': 'gastronomia',
    })

from time import time

from authlib.integrations.base_client import OAuthError
from django.conf import settings
from django.contrib import messages
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import transaction
from django.shortcuts import redirect, render
from django.utils.text import slugify
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_GET, require_POST, require_http_methods
from joserfc.errors import JoseError
from requests.exceptions import RequestException

from tenants import registro_views as alta
from tenants.registro_forms import RegistroEmpresaForm
from tenants.services import IdentidadDuplicada
from . import google_auth, otp_login, views
from .models import CustomUser, LoginAccessLog


def _error(request, mensaje='No se pudo iniciar sesión con Google. Intenta con tu usuario y contraseña.'):
    messages.error(request, mensaje)
    return redirect('accounts:login')


@never_cache
@require_POST
def iniciar(request):
    if request.user.is_authenticated or not google_auth.disponible(request):
        return redirect('accounts:login')
    request.session.pop('google_alta', None)
    request.session.pop('google_otp', None)
    request.session.pop(views.SESION_OTP_USUARIO_ID, None)
    try:
        return google_auth.cliente().authorize_redirect(request, settings.GOOGLE_REDIRECT_URI)
    except (OAuthError, RequestException, ValueError):
        return _error(request)


def _entrar(request, usuario):
    otp_login.registrar_evento(request, LoginAccessLog.Evento.VALIDADO, usuario=usuario)
    return views._completar_login(request, usuario, google=True)


@never_cache
@require_GET
def callback(request):
    if request.user.is_authenticated or not google_auth.disponible(request):
        return redirect('accounts:login')
    if not request.GET.get('code') or not request.GET.get('state') or 'error' in request.GET:
        return _error(request)
    try:
        # Authlib valida state, PKCE, firma, emisor, audiencia, vigencia y nonce.
        token = google_auth.cliente().authorize_access_token(request)
        perfil = token.get('userinfo') or {}
        if not token.get('id_token') or not perfil.get('sub') or perfil.get('email_verified') is not True:
            return _error(request)
        correo = (perfil.get('email') or '').strip().lower()
        validate_email(correo)
    except (OAuthError, JoseError, RequestException, ValidationError, ValueError):
        return _error(request)

    request.session.pop('google_alta', None)
    usuarios = list(CustomUser.objects.filter(email__iexact=correo)[:2])
    if not usuarios:
        request.session.cycle_key()
        request.session['google_alta'] = {
            'correo': correo, 'nombres': perfil.get('given_name') or perfil.get('name', ''),
            'apellidos': perfil.get('family_name', ''), 'vence': time() + 900,
        }
        return redirect('accounts:google_registro')

    usuario = usuarios[0]
    if len(usuarios) != 1 or not usuario.is_active or usuario.is_superuser or not views._empresas_login(usuario, True):
        return _error(request)

    # Sin Gmail o Workspace Google no garantiza la titularidad actual del buzón.
    if not correo.endswith('@gmail.com') and not perfil.get('hd'):
        try:
            otp_login.generar_y_enviar_codigo(request, usuario)
        except (otp_login.EnvioCodigoError, otp_login.SolicitudLimitadaError) as error:
            return _error(request, str(error))
        request.session[views.SESION_OTP_USUARIO_ID] = usuario.pk
        request.session['google_otp'] = usuario.email
        return redirect('accounts:login_verificar')
    return _entrar(request, usuario)


@transaction.atomic
def _crear(form, ip):
    solicitud = alta.crear_desde_formulario(form, form.propietario(), ip)
    if not alta._verificar_solicitud(solicitud.pk, form.cleaned_data['password']):
        raise IdentidadDuplicada
    return CustomUser.objects.get(pk=solicitud.propietario_id)


@never_cache
@sensitive_post_parameters('password', 'confirmacion')
@require_http_methods(['GET', 'POST'])
def registro(request):
    if request.user.is_authenticated:
        return redirect('accounts:login')
    perfil = request.session.get('google_alta')
    if not perfil or perfil['vence'] <= time() or not google_auth.disponible(request):
        request.session.pop('google_alta', None)
        return _error(request, 'Vuelve a iniciar sesión con Google para completar el registro.')

    inicial = {k: perfil[k] for k in ('correo', 'nombres', 'apellidos')}
    inicial['usuario'] = slugify(perfil['correo'].split('@')[0])
    form = RegistroEmpresaForm(request.POST if request.method == 'POST' else None, initial=inicial)
    form.fields['correo'].disabled = True
    if request.method == 'POST':
        ip = alta._ip_registro(request)
        if not alta._permitir_intento('alta', ip) or request.POST.get('sitio_web'):
            return _error(request, 'No se puede completar el registro ahora. Inténtalo más tarde.')
        if form.is_valid():
            try:
                usuario = _crear(form, ip)
            except IdentidadDuplicada:
                form.add_error(None, 'No se pudo registrar la empresa. Revisa el NIT, el usuario y el correo.')
            else:
                return _entrar(request, usuario)
    return render(request, 'accounts/registro_empresa.html', {
        'titulo': 'Termina de registrar tu empresa', 'form': form,
        'documentos': alta._documentos(), 'google': True,
    })

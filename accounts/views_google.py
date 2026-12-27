import logging
from secrets import token_urlsafe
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
from tenants.registro_forms import RegistroGoogleForm
from tenants.services import IdentidadDuplicada
from . import google_auth, otp_login, views
from .models import CustomUser, LoginAccessLog


logger = logging.getLogger(__name__)
SOPORTE = 'Tu cuenta o empresa está inactiva o suspendida. Contacta a soporte de GLT.'


def _error(request, motivo, mensaje='No se pudo iniciar sesión con Google. Intenta con tu usuario y contraseña.'):
    logger.warning('google_login motivo=%s https=%s', motivo, request.is_secure())
    messages.error(request, mensaje, extra_tags='google')
    return redirect('accounts:login')


@never_cache
@require_POST
def iniciar(request):
    if request.user.is_authenticated or not google_auth.disponible(request, diagnosticar=True):
        return redirect('accounts:login')
    request.session.pop('google_alta', None)
    request.session.pop('google_otp', None)
    request.session.pop(views.SESION_OTP_USUARIO_ID, None)
    try:
        return google_auth.cliente().authorize_redirect(request, settings.GOOGLE_REDIRECT_URI)
    except (OAuthError, RequestException, ValueError) as exc:
        return _error(request, 'inicio_' + type(exc).__name__)


def _entrar(request, usuario):
    otp_login.registrar_evento(request, LoginAccessLog.Evento.VALIDADO, usuario=usuario)
    return views._completar_login(request, usuario, google=True)


@never_cache
@require_GET
def callback(request):
    if request.user.is_authenticated or not google_auth.disponible(request, diagnosticar=True):
        return redirect('accounts:login')
    if request.GET.get('error') == 'access_denied':
        return _error(request, 'acceso_cancelado', 'Se canceló el acceso con Google.')
    if not request.GET.get('code') or not request.GET.get('state') or 'error' in request.GET:
        return _error(request, 'retorno_incompleto')
    try:
        # Authlib valida state, PKCE, firma, emisor, audiencia, vigencia y nonce.
        token = google_auth.cliente().authorize_access_token(request)
        perfil = token.get('userinfo') or {}
        if not token.get('id_token') or not perfil.get('sub') or perfil.get('email_verified') is not True:
            return _error(request, 'identidad_sin_verificar')
        correo = (perfil.get('email') or '').strip().lower()
        validate_email(correo)
    except (OAuthError, JoseError, RequestException, ValidationError, ValueError) as exc:
        # No incluir la respuesta, el código de autorización ni el token en los logs.
        codigo = getattr(exc, 'error', None)
        permitidos = ('invalid_client', 'invalid_grant', 'mismatching_state', 'redirect_uri_mismatch')
        return _error(request, 'callback_' + (codigo if codigo in permitidos else type(exc).__name__))

    request.session.pop('google_alta', None)
    usuarios = list(CustomUser.objects.filter(email__iexact=correo)[:2])
    if not usuarios:
        request.session.cycle_key()
        request.session['google_alta'] = {
            'flujo': token_urlsafe(24), 'correo': correo, 'nombres': perfil.get('given_name') or perfil.get('name', ''),
            'apellidos': perfil.get('family_name', ''), 'vence': time() + 900,
        }
        return redirect('tenants_registro:inicio')

    usuario = usuarios[0]
    if len(usuarios) != 1:
        return _error(request, 'correo_ambiguo', 'Hay varias cuentas con este correo. Contacta a soporte de GLT.')
    if usuario.is_superuser:
        return _error(request, 'superadmin', 'Para superadministración, ingresa con tu contraseña.')
    if not usuario.is_active:
        return _error(request, 'usuario_inactivo', SOPORTE)
    empresas = list(usuario.empresas_para_login)
    if not empresas:
        return _error(request, 'sin_empresa', 'Tu cuenta no tiene una empresa asignada. Contacta a soporte de GLT.')
    if not any(e.esta_activa for e in empresas):
        return _error(request, 'empresa_inactiva', SOPORTE)

    # Sin Gmail o Workspace Google no garantiza la titularidad actual del buzón.
    if not correo.endswith('@gmail.com') and not perfil.get('hd'):
        try:
            otp_login.generar_y_enviar_codigo(request, usuario)
        except (otp_login.EnvioCodigoError, otp_login.SolicitudLimitadaError) as error:
            return _error(request, 'codigo_correo', str(error))
        request.session[views.SESION_OTP_USUARIO_ID] = usuario.pk
        request.session['google_otp'] = usuario.email
        return redirect('accounts:login_verificar')
    return _entrar(request, usuario)


@transaction.atomic
def _crear(form, ip):
    solicitud = alta.crear_desde_formulario(form, form.propietario(), ip)
    # El servicio crea un usuario con contraseña inutilizable al recibir None.
    # Activar exclusivamente los objetos recién creados en esta transacción.
    alta._activar(solicitud, solicitud.empresa, solicitud.propietario)
    return solicitud.propietario


@never_cache
@sensitive_post_parameters('password', 'confirmacion')
@require_http_methods(['GET', 'POST'])
def registro(request):
    if request.user.is_authenticated:
        return redirect('accounts:login')
    perfil = request.session.get('google_alta')
    if not perfil or perfil['vence'] <= time() or not google_auth.disponible(request, diagnosticar=True):
        request.session.pop('google_alta', None)
        return _error(request, 'registro_caducado', 'Vuelve a iniciar sesión con Google para completar el registro.')

    if request.method == 'POST' and request.POST.get('alta_google') != perfil['flujo']:
        return _error(request, 'flujo_invalido', 'El registro cambió. Vuelve a comenzar con Google.')
    inicial = {k: perfil[k] for k in ('correo', 'nombres', 'apellidos')}
    inicial['usuario'] = slugify(perfil['correo'].split('@')[0])
    form = RegistroGoogleForm(request.POST if request.method == 'POST' else None, initial=inicial)
    if request.method == 'POST':
        ip = alta._ip_registro(request)
        if not alta._permitir_intento('alta', ip) or request.POST.get('sitio_web'):
            return _error(request, 'limite_alta', 'No se puede completar el registro ahora. Inténtalo más tarde.')
        if form.is_valid():
            try:
                usuario = _crear(form, ip)
            except IdentidadDuplicada:
                form.add_error(None, 'No se pudo registrar la empresa. Revisa el NIT, el usuario y el correo.')
            else:
                return _entrar(request, usuario)
    return render(request, 'accounts/registro_empresa.html', {
        'titulo': 'Termina de registrar tu empresa', 'form': form,
        'documentos': alta._documentos(), 'google': True, 'flujo': perfil['flujo'],
    })

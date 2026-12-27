"""Registro público y verificación de correo del propietario."""

import logging
import os
from functools import partial
from ipaddress import ip_address
from smtplib import SMTPRecipientsRefused, SMTPResponseException
from uuid import UUID, uuid4

from django.conf import settings
from django.contrib.auth.hashers import check_password
from django.core import signing
from django.core.mail import EmailMessage, send_mail
from django.db import IntegrityError, transaction
from django.db.models import F
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.crypto import constant_time_compare, salted_hmac
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_http_methods

from accounts.models import CustomUser
from cotizaciones.gmail import ErrorGmail, VARIABLES_GMAIL, enviar_gmail

from .models import Empresa, IntentosRegistroEmpresa, RegistroEmpresaPendiente
from .registro_forms import RegistroEmpresaForm, VerificarCodigoRegistroForm, VerificarRegistroForm
from .services import IdentidadDuplicada, crear_empresa_con_prueba

logger = logging.getLogger(__name__)
SAL_VERIFICACION = 'tenants.registro.empresa.v1'
SAL_CODIGO = 'tenants.registro.codigo.v1'
VIGENCIA_CODIGO = 15 * 60
VIGENCIA_ENLACE = 48 * 60 * 60
VENTANA_INTENTOS = 15 * 60
MAX_INTENTOS = 5
MENSAJE_RECIBIDO = (
    'Si el registro puede continuar, recibirás un código para verificar tu correo. '
    'Revisa también el correo no deseado.'
)
MENSAJE_ENLACE = 'El enlace o la contraseña no son válidos, o el correo ya fue verificado.'


def _ip_registro(request):
    # En Vercel el encabezado x-vercel-forwarded-for lo escribe la plataforma.
    origen = request.META.get('REMOTE_ADDR', '')
    if os.environ.get('VERCEL') == '1':
        origen = request.META.get('HTTP_X_VERCEL_FORWARDED_FOR') or origen
    try:
        ip = ip_address(origen)
    except ValueError:
        return None
    return str(getattr(ip, 'ipv4_mapped', None) or ip)


def _permitir_intento(accion, ip):
    ventana = int(timezone.now().timestamp()) // VENTANA_INTENTOS
    clave = f'{accion}:{ventana}:{ip or "desconocida"}'
    IntentosRegistroEmpresa.objects.get_or_create(clave=clave, defaults={'ventana': ventana})
    permitida = bool(IntentosRegistroEmpresa.objects.filter(
        clave=clave, total__lt=MAX_INTENTOS,
    ).update(total=F('total') + 1))
    if permitida:
        IntentosRegistroEmpresa.objects.filter(ventana__lt=ventana - 96).delete()
    return permitida


def _panel(usuario):
    return redirect('platform_admin:dashboard' if usuario.es_superadmin_plataforma else 'dashboard:index')


def _codigo_verificacion(token):
    resumen = salted_hmac(SAL_CODIGO, token, algorithm='sha256').hexdigest()
    return f'{int(resumen, 16) % 1_000_000:06d}'


def _enviar_verificacion(correo, enlace, codigo):
    asunto = 'Verifica tu correo para GLT Cloud'
    mensaje = (
        f'Tu código de verificación es {codigo}.\n\n'
        f'Abre esta página e ingresa el código y tu contraseña:\n{enlace}\n\n'
        'El código vence en 15 minutos. Si no solicitaste el registro, ignora este correo.'
    )
    en_vercel = os.getenv('VERCEL') == '1'
    remitente_gmail = os.getenv('COTIZACIONES_FROM_EMAIL', '').strip()
    try:
        if en_vercel and remitente_gmail and all(
            os.getenv(variable, '').strip() for variable in VARIABLES_GMAIL.values()
        ):
            enviar_gmail(EmailMessage(asunto, mensaje, remitente_gmail, [correo]))
        elif en_vercel and settings.EMAIL_BACKEND == 'django.core.mail.backends.console.EmailBackend':
            logger.error('El registro en Vercel no tiene un transporte de correo configurado.')
        elif not send_mail(asunto, mensaje, settings.DEFAULT_FROM_EMAIL, [correo]):
            logger.warning('El transporte no confirmó el envío del código de registro.')
    except ErrorGmail as error:
        logger.warning('Falló el correo de verificación de registro mediante Gmail API: %s', error)
    except SMTPResponseException as error:
        logger.warning(
            'Falló el envío de un correo de verificación de registro: %s (SMTP %d).',
            type(error).__name__, error.smtp_code,
        )
    except SMTPRecipientsRefused:
        logger.warning('Falló el envío de un correo de verificación de registro: destinatario rechazado.')
    except OSError as error:
        logger.warning(
            'Falló el envío de un correo de verificación de registro: %s (errno=%s).',
            type(error).__name__, error.errno,
        )


def _programar_verificacion(request, registro):
    token = signing.dumps([str(registro.pk), uuid4().hex], salt=SAL_CODIGO)
    ruta = reverse('tenants_registro:verificar', kwargs={'token': token})
    enlace = request.build_absolute_uri(ruta)
    transaction.on_commit(partial(_enviar_verificacion, registro.correo, enlace, _codigo_verificacion(token)))


def _documentos():
    return {
        'terminos_url': os.environ.get('REGISTRO_TERMINOS_URL', ''),
        'tratamiento_url': os.environ.get('REGISTRO_TRATAMIENTO_URL', ''),
    }


def crear_desde_formulario(form, propietario, ip):
    datos = form.cleaned_data
    return crear_empresa_con_prueba(
        form.save(commit=False), propietario, datos.get('password'), motivos=datos['motivos'],
        detalles=datos['detalles'], recibir_actualizaciones=datos['recibir_actualizaciones'],
        ip=ip, versiones_consentimiento={
            'terminos': os.environ.get('REGISTRO_TERMINOS_VERSION', '')[:20],
            'tratamiento_datos': os.environ.get('REGISTRO_TRATAMIENTO_VERSION', '')[:20],
        },
    )


@never_cache
@sensitive_post_parameters('password', 'confirmacion')
@require_http_methods(['GET', 'POST'])
def registro(request):
    if request.user.is_authenticated:
        return _panel(request.user)

    from accounts import google_auth, views_google

    if request.GET.get('normal') == '1' and request.method == 'GET':
        request.session.pop('google_alta', None)
        return redirect('tenants_registro:inicio')
    if 'google_alta' in request.session or 'alta_google' in request.POST:
        return views_google.registro(request)

    form = RegistroEmpresaForm(request.POST if request.method == 'POST' else None)
    contexto = {'form': form, 'documentos': _documentos(), 'titulo': 'Registra tu empresa',
                'mostrar_google': google_auth.disponible(request)}
    if request.method == 'GET':
        return render(request, 'accounts/registro_empresa.html', contexto)

    ip = _ip_registro(request)
    if not _permitir_intento('alta', ip):
        return render(request, 'accounts/registro_empresa.html', {
            'titulo': contexto['titulo'], 'aviso': 'Demasiados intentos. Vuelve a intentarlo en unos minutos.',
        }, status=429)

    recibido = {'titulo': 'Revisa tu correo', 'aviso': MENSAJE_RECIBIDO}
    if request.POST.get('sitio_web'):
        return render(request, 'accounts/registro_empresa.html', recibido)
    if not form.is_valid():
        return render(request, 'accounts/registro_empresa.html', contexto)

    datos = form.cleaned_data
    propietario = form.propietario()
    try:
        solicitud = crear_desde_formulario(form, propietario, ip)
    except IdentidadDuplicada:
        # Permite reenviar si quien repite el formulario conoce la contraseña
        # original y coincide la identidad completa del alta aún pendiente.
        solicitud = RegistroEmpresaPendiente.objects.filter(
            empresa__nit__iexact=datos['nit'], correo__iexact=propietario.email,
            propietario__username__iexact=propietario.username,
            propietario__is_active=False, verificado_en__isnull=True,
        ).select_related('propietario').first()
        if solicitud is None or not check_password(datos['password'], solicitud.propietario.password):
            solicitud = None
    except IntegrityError:
        logger.warning('Conflicto de integridad durante el registro de una empresa.')
        solicitud = None

    if solicitud:
        _programar_verificacion(request, solicitud)
    return render(request, 'accounts/registro_empresa.html', recibido)


@transaction.atomic
def _verificar_solicitud(pk, password):
    solicitud = RegistroEmpresaPendiente.objects.select_for_update().filter(
        pk=pk, verificado_en__isnull=True,
    ).first()
    if solicitud is None:
        return False
    empresa = Empresa.objects.select_for_update().get(pk=solicitud.empresa_id)
    usuario = CustomUser.objects.select_for_update().get(pk=solicitud.propietario_id)
    if (
        empresa.estado != Empresa.Estado.SUSPENDIDA
        or usuario.empresa_id != empresa.pk
        or usuario.email != solicitud.correo
        or usuario.is_active
        or not check_password(password, usuario.password)
    ):
        return False

    _activar(solicitud, empresa, usuario)
    return True


def _activar(solicitud, empresa, usuario):
    """Para uso dentro de la transacción que comprobó la identidad."""
    solicitud.verificado_en = timezone.now()
    solicitud.save(update_fields=['verificado_en'])
    empresa.estado = Empresa.Estado.PRUEBA
    empresa.save(update_fields=['estado'])
    usuario.is_active = True
    usuario.save(update_fields=['is_active'])


@never_cache
@sensitive_post_parameters('password', 'codigo')
@require_http_methods(['GET', 'POST'])
def verificar(request, token):
    if request.user.is_authenticated:
        return _panel(request.user)
    contexto = {'titulo': 'Verifica tu correo', 'verificacion': True}
    status = 200
    requiere_codigo = True
    try:
        try:
            registro_id, _ = signing.loads(token, salt=SAL_CODIGO, max_age=VIGENCIA_CODIGO)
        except signing.SignatureExpired:
            raise
        except signing.BadSignature:
            registro_id = signing.loads(token, salt=SAL_VERIFICACION, max_age=VIGENCIA_ENLACE)
            requiere_codigo = False
        pk = UUID(registro_id)
    except (signing.BadSignature, ValueError, AttributeError):
        contexto['aviso'] = MENSAJE_ENLACE
        status = 400
    else:
        clase_form = VerificarCodigoRegistroForm if requiere_codigo else VerificarRegistroForm
        form = clase_form(request.POST if request.method == 'POST' else None)
        contexto['form'] = form
        if request.method == 'POST':
            if not _permitir_intento('verificacion', _ip_registro(request)):
                contexto.pop('form')
                contexto['aviso'] = 'Demasiados intentos. Vuelve a intentarlo en unos minutos.'
                status = 429
            elif form.is_valid():
                codigo_correcto = not requiere_codigo or constant_time_compare(
                    form.cleaned_data['codigo'], _codigo_verificacion(token),
                )
                if codigo_correcto and _verificar_solicitud(pk, form.cleaned_data['password']):
                    contexto = {'titulo': 'Correo verificado', 'aviso': 'Tu empresa está lista. Ya puedes iniciar sesión.'}
                else:
                    form.add_error(None, 'El código o la contraseña no son válidos, o el correo ya fue verificado.'
                                   if requiere_codigo else MENSAJE_ENLACE)
                    status = 400

    response = render(request, 'accounts/registro_verificar.html', contexto, status=status)
    response['Referrer-Policy'] = 'same-origin'
    return response

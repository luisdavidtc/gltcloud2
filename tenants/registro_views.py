"""Registro público y verificación de correo del propietario."""

import logging
import os
from functools import partial
from ipaddress import ip_address
from smtplib import SMTPRecipientsRefused, SMTPResponseException
from uuid import UUID

from django.conf import settings
from django.contrib.auth.hashers import check_password
from django.core import signing
from django.core.mail import send_mail
from django.db import IntegrityError, transaction
from django.db.models import F
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_http_methods

from accounts.models import CustomUser

from .models import Empresa, IntentosRegistroEmpresa, RegistroEmpresaPendiente
from .registro_forms import RegistroEmpresaForm, VerificarRegistroForm
from .services import IdentidadDuplicada, crear_empresa_con_prueba

logger = logging.getLogger(__name__)
SAL_VERIFICACION = 'tenants.registro.empresa.v1'
VIGENCIA_ENLACE = 48 * 60 * 60
VENTANA_INTENTOS = 15 * 60
MAX_INTENTOS = 5
MENSAJE_RECIBIDO = (
    'Si el registro puede continuar, recibirás un enlace para verificar tu correo. '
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


def _enviar_verificacion(correo, enlace):
    try:
        send_mail(
            'Verifica tu correo para GLT Cloud',
            f'Abre este enlace y confirma la contraseña que elegiste al registrarte:\n{enlace}\n\n'
            'El enlace vence en 48 horas. Si no solicitaste el registro, ignora este correo.',
            settings.DEFAULT_FROM_EMAIL, [correo],
        )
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
    token = signing.dumps(str(registro.pk), salt=SAL_VERIFICACION)
    ruta = reverse('tenants_registro:verificar', kwargs={'token': token})
    enlace = request.build_absolute_uri(ruta)
    transaction.on_commit(partial(_enviar_verificacion, registro.correo, enlace))


def _documentos():
    return {
        'terminos_url': os.environ.get('REGISTRO_TERMINOS_URL', ''),
        'tratamiento_url': os.environ.get('REGISTRO_TRATAMIENTO_URL', ''),
    }


@never_cache
@sensitive_post_parameters('password', 'confirmacion')
@require_http_methods(['GET', 'POST'])
def registro(request):
    if request.user.is_authenticated:
        return _panel(request.user)

    form = RegistroEmpresaForm(request.POST if request.method == 'POST' else None)
    contexto = {'form': form, 'documentos': _documentos(), 'titulo': 'Registra tu empresa'}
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
        solicitud = crear_empresa_con_prueba(
            form.save(commit=False), propietario, datos['password'], motivos=datos['motivos'],
            detalles=datos['detalles'], ip=ip, versiones_consentimiento={
                'terminos': os.environ.get('REGISTRO_TERMINOS_VERSION', '')[:20],
                'tratamiento_datos': os.environ.get('REGISTRO_TRATAMIENTO_VERSION', '')[:20],
            },
        )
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

    solicitud.verificado_en = timezone.now()
    solicitud.save(update_fields=['verificado_en'])
    empresa.estado = Empresa.Estado.PRUEBA
    empresa.save(update_fields=['estado'])
    usuario.is_active = True
    usuario.save(update_fields=['is_active'])
    return True


@never_cache
@sensitive_post_parameters('password')
@require_http_methods(['GET', 'POST'])
def verificar(request, token):
    if request.user.is_authenticated:
        return _panel(request.user)
    contexto = {'titulo': 'Verifica tu correo', 'verificacion': True}
    status = 200
    try:
        pk = UUID(signing.loads(token, salt=SAL_VERIFICACION, max_age=VIGENCIA_ENLACE))
    except (signing.BadSignature, ValueError, AttributeError):
        contexto['aviso'] = MENSAJE_ENLACE
        status = 400
    else:
        form = VerificarRegistroForm(request.POST if request.method == 'POST' else None)
        contexto['form'] = form
        if request.method == 'POST':
            if not _permitir_intento('verificacion', _ip_registro(request)):
                contexto.pop('form')
                contexto['aviso'] = 'Demasiados intentos. Vuelve a intentarlo en unos minutos.'
                status = 429
            elif form.is_valid():
                if _verificar_solicitud(pk, form.cleaned_data['password']):
                    contexto = {'titulo': 'Correo verificado', 'aviso': 'Tu empresa está lista. Ya puedes iniciar sesión.'}
                else:
                    form.add_error(None, MENSAJE_ENLACE)
                    status = 400

    response = render(request, 'accounts/registro_empresa.html', contexto, status=status)
    response['Referrer-Policy'] = 'same-origin'
    return response

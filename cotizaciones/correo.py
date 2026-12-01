"""Envío compartido: conserva el backend EMAIL_* y registra cada intento."""
import logging
import os
from smtplib import SMTPAuthenticationError, SMTPRecipientsRefused, SMTPSenderRefused
from django.conf import settings
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.validators import validate_email
from django.core.mail import EmailMultiAlternatives, get_connection
from .access import exigir
from .gmail import ErrorGmail, enviar_gmail
from .models import EnvioCotizacion
from .pdf import generar_pdf

logger = logging.getLogger(__name__)

def enviar_cotizacion(request, cot):
    empresa = exigir(request, 'enviar_cotizacion')
    if cot.empresa_id != empresa.pk:
        raise PermissionDenied('El documento no pertenece a la empresa activa.')
    destinatario = (cot.cliente.email or '').strip()
    try:
        validate_email(destinatario)
    except ValidationError:
        return {'correo_enviado': False, 'correo_destinatario': destinatario,
                'correo_error': 'El cliente no tiene un correo válido registrado.'}
    envio = EnvioCotizacion.objects.create(cotizacion=cot, usuario=request.user,
                                           destinatario=destinatario)
    envio.enviado = False
    envio.error = ''
    usa_gmail = os.getenv('COTIZACIONES_CORREO_TRANSPORTE', '').strip().lower() == 'gmail_api'
    etapa = 'configuración de correo'
    try:
        if not usa_gmail and settings.EMAIL_BACKEND in {
            'django.core.mail.backends.console.EmailBackend',
            'django.core.mail.backends.dummy.EmailBackend',
            'django.core.mail.backends.filebased.EmailBackend',
        }:
            raise RuntimeError('Backend sin entrega de correo')
        etapa = 'remitente'
        remitente = (os.getenv('COTIZACIONES_FROM_EMAIL', '').strip()
                     or settings.EMAIL_HOST_USER.strip() or settings.DEFAULT_FROM_EMAIL.strip())
        validate_email(remitente)
        etapa = 'PDF'
        contenido = generar_pdf(cot)
        etapa = 'Gmail API' if usa_gmail else 'SMTP'
        correo = EmailMultiAlternatives(
            subject=f'{cot.empresa.nombre_comercial} · {cot.codigo}',
            body=f'Adjuntamos la cotización {cot.codigo}. Válida hasta {cot.fecha_validez:%d/%m/%Y}.',
            from_email=remitente, to=[destinatario], connection=None if usa_gmail else get_connection(timeout=15))
        correo.attach(f'{cot.codigo}.pdf', contenido, 'application/pdf')
        envio.enviado = enviar_gmail(correo) if usa_gmail else correo.send(fail_silently=False) == 1
        if not envio.enviado:
            envio.error = 'El backend de correo no confirmó el envío.'
    except Exception as exc:
        # La cotización ya está guardada. No devolver credenciales ni respuesta SMTP.
        envio.error = f'{etapa}: {type(exc).__name__}'[:150]
        logger.warning('Fallo al enviar cotizacion id=%s etapa=%s tipo=%s', cot.pk, etapa, type(exc).__name__)
        if etapa == 'configuración de correo':
            mensaje = 'El despliegue no tiene un servicio de correo activo. Verifica EMAIL_HOST en Vercel Production.'
        elif etapa == 'remitente':
            mensaje = 'La dirección remitente no es válida. Revisa COTIZACIONES_FROM_EMAIL en Vercel Production.'
        elif etapa == 'PDF':
            mensaje = 'No se pudo generar el PDF adjunto. Prueba Descargar PDF y revisa el error de la cotización.'
        elif isinstance(exc, ErrorGmail):
            mensaje = str(exc)
        elif isinstance(exc, SMTPAuthenticationError):
            mensaje = 'El servidor de correo rechazó el usuario o la contraseña SMTP.'
        elif isinstance(exc, SMTPSenderRefused):
            mensaje = 'El servidor de correo rechazó el remitente. Verifica que la cuenta SMTP pueda enviar desde esa dirección.'
        elif isinstance(exc, SMTPRecipientsRefused):
            mensaje = 'El servidor de correo rechazó el destinatario. Verifica el correo registrado en el cliente.'
        else:
            mensaje = 'No se pudo conectar o completar el envío SMTP. Revisa el servicio de correo.'
    else:
        mensaje = envio.error
    envio.save(update_fields=['enviado', 'error'])
    return {'correo_enviado': envio.enviado, 'correo_destinatario': destinatario,
            'correo_error': '' if envio.enviado else mensaje}

def intentar_envio(request, cot):
    try:
        return enviar_cotizacion(request, cot)
    except PermissionDenied:
        return {'correo_enviado': False, 'correo_destinatario': '',
                'correo_error': 'No tienes permiso para enviar esta cotización por correo.'}
    except Exception as exc:
        logger.warning('Fallo al registrar envio cotizacion id=%s tipo=%s', cot.pk, type(exc).__name__)
        return {'correo_enviado': False, 'correo_destinatario': '',
                'correo_error': 'La cotización está guardada, pero el envío no pudo completarse.'}

"""Envío compartido: conserva el backend EMAIL_* y registra cada intento."""
import logging
import os
from django.conf import settings
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.validators import validate_email
from django.core.mail import EmailMultiAlternatives, get_connection
from .access import exigir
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
    try:
        if settings.EMAIL_BACKEND in {
            'django.core.mail.backends.console.EmailBackend',
            'django.core.mail.backends.dummy.EmailBackend',
            'django.core.mail.backends.filebased.EmailBackend',
        }:
            raise RuntimeError('Backend sin entrega de correo')
        remitente = os.getenv('COTIZACIONES_FROM_EMAIL', '').strip() or settings.EMAIL_HOST_USER or settings.DEFAULT_FROM_EMAIL
        validate_email(remitente)
        contenido = generar_pdf(cot)
        correo = EmailMultiAlternatives(
            subject=f'{cot.empresa.nombre_comercial} · {cot.codigo}',
            body=f'Adjuntamos la cotización {cot.codigo}. Válida hasta {cot.fecha_validez:%d/%m/%Y}.',
            from_email=remitente, to=[destinatario], connection=get_connection(timeout=15))
        correo.attach(f'{cot.codigo}.pdf', contenido, 'application/pdf')
        envio.enviado = correo.send(fail_silently=False) == 1
        if not envio.enviado:
            envio.error = 'El backend de correo no confirmó el envío.'
    except Exception as exc:
        # La cotización ya está guardada. No devolver credenciales ni respuesta SMTP.
        envio.error = type(exc).__name__[:150]
        logger.warning('Fallo al enviar cotizacion id=%s tipo=%s', cot.pk, type(exc).__name__)
    envio.save(update_fields=['enviado', 'error'])
    return {'correo_enviado': envio.enviado, 'correo_destinatario': destinatario,
            'correo_error': '' if envio.enviado else
                'No se pudo enviar el correo. Revisa el servicio de correo y reintenta el envío del documento guardado.'}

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

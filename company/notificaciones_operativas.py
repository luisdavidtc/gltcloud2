"""Avisos optativos de los documentos guardados, sin cambiar su transacción."""

import logging
import os

from django.contrib.auth import get_user_model
from django.db import transaction

from cashregister.notificaciones import _correo
from sales import whatsapp
from sales.documentos import normalizar_telefono

from .models import Company

logger = logging.getLogger(__name__)


def programar_aviso(empresa, evento, titulo, resumen):
    transaction.on_commit(lambda: avisar_dueno(empresa, evento, titulo, resumen), robust=True)


def avisar_dueno(empresa, evento, titulo, resumen):
    preferencias = Company.objects.filter(empresa=empresa).values_list('preferencias_notificaciones', flat=True).first() or {}
    canales = {
        canal for canal in ('correo', 'whatsapp')
        if preferencias.get(canal, {}).get('activo') and evento in preferencias[canal].get('eventos', [])
    }
    if not canales:
        return

    usuarios = get_user_model().objects.filter(role='admin', es_dueno=True, is_active=True)
    duenos = list(usuarios.filter(empresa=empresa).values_list('email', 'telefono'))
    if not duenos and empresa.empresa_principal_id:
        duenos = list(usuarios.filter(empresa_id=empresa.empresa_principal_id).values_list('email', 'telefono'))

    if 'correo' in canales:
        for direccion in dict.fromkeys(email.strip() for email, _ in duenos if email and email.strip()):
            try:
                _correo(direccion, titulo, f'{empresa.nombre_comercial}\n\n{resumen}')
            except Exception as exc:
                logger.warning('Falló el correo operativo %s (empresa %s, %s)', evento, empresa.pk, type(exc).__name__)
    if 'whatsapp' not in canales:
        return
    plantilla = os.getenv('WHATSAPP_CLOUD_TREASURY_TEMPLATE', '').strip()
    idioma = os.getenv('WHATSAPP_CLOUD_TREASURY_LANGUAGE', 'es_CO').strip()
    if not plantilla or not whatsapp.disponible():
        logger.warning('WhatsApp operativo pendiente de configuración para empresa %s', empresa.pk)
        return
    for telefono in dict.fromkeys(filter(None, (normalizar_telefono(numero) for _, numero in duenos))):
        try:
            whatsapp.enviar_plantilla_texto(telefono, plantilla, idioma, (empresa.nombre_comercial, titulo, resumen))
        except Exception as exc:
            logger.warning('Falló WhatsApp operativo %s (empresa %s, %s)', evento, empresa.pk, type(exc).__name__)

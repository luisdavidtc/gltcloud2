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


def _canales(empresa, evento):
    preferencias = Company.objects.filter(empresa=empresa).values_list('preferencias_notificaciones', flat=True).first() or {}
    return {
        canal for canal in ('correo', 'whatsapp')
        if preferencias.get(canal, {}).get('activo') and evento in preferencias[canal].get('eventos', [])
    }


def avisar_dueno(empresa, evento, titulo, resumen, *, prefijo_plantilla=None, parametros=None):
    canales = _canales(empresa, evento)
    if not canales:
        return

    usuarios = get_user_model().objects.filter(role='admin', es_dueno=True, is_active=True)
    duenos = list(usuarios.filter(empresa=empresa).values_list('email', 'telefono'))
    if not duenos and empresa.empresa_principal_id:
        duenos = list(usuarios.filter(empresa_id=empresa.empresa_principal_id).values_list('email', 'telefono'))

    _enviar(empresa, evento, canales, duenos, titulo, resumen,
            prefijo_plantilla=prefijo_plantilla, parametros=parametros)


def avisar_servicio_listo(orden):
    from core.modulos import empresa_tiene_modulo

    empresa = orden.empresa
    if not empresa_tiene_modulo(empresa, 'reparaciones'):
        return
    titulo = f'Servicio {orden.numero_orden} listo para entrega'
    resumen = f'La orden {orden.numero_orden} está lista para entrega.'
    plantilla = 'WHATSAPP_CLOUD_SERVICE_READY'
    avisar_dueno(empresa, 'servicio_listo', titulo, resumen, prefijo_plantilla=plantilla)
    canales = _canales(empresa, 'servicio_listo_cliente')
    if canales:
        cliente = orden.cliente
        _enviar(empresa, 'servicio_listo_cliente', canales, [(cliente.email, cliente.telefono)],
                titulo, resumen, prefijo_plantilla=plantilla)


def _enviar(empresa, evento, canales, contactos, titulo, resumen, *, prefijo_plantilla=None, parametros=None):
    if 'correo' in canales:
        for direccion in dict.fromkeys(email.strip() for email, _ in contactos if email and email.strip()):
            try:
                _correo(direccion, titulo, f'{empresa.nombre_comercial}\n\n{resumen}')
            except Exception as exc:
                logger.warning('Falló el correo operativo %s (empresa %s, %s)', evento, empresa.pk, type(exc).__name__)
    if 'whatsapp' not in canales:
        return
    prefijo = prefijo_plantilla or 'WHATSAPP_CLOUD_TREASURY'
    plantilla = os.getenv(f'{prefijo}_TEMPLATE', '').strip()
    idioma = os.getenv(f'{prefijo}_LANGUAGE', 'es_CO').strip()
    parametros = parametros or (empresa.nombre_comercial, titulo, resumen)
    if not plantilla or not whatsapp.disponible():
        logger.warning('WhatsApp operativo pendiente de configuración para empresa %s', empresa.pk)
        return
    for telefono in dict.fromkeys(filter(None, (normalizar_telefono(numero) for _, numero in contactos))):
        try:
            whatsapp.enviar_plantilla_texto(telefono, plantilla, idioma, parametros)
        except Exception as exc:
            logger.warning('Falló WhatsApp operativo %s (empresa %s, %s)', evento, empresa.pk, type(exc).__name__)

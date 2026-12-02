"""Envío de mensajes por la API oficial de WhatsApp Business (Cloud API de Meta).

Sin dependencias nuevas (urllib). Si no hay token y phone-id configurados
(`WHATSAPP_CLOUD_TOKEN`, `WHATSAPP_CLOUD_PHONE_ID`), `disponible()` es False y el
POS usa el enlace manual wa.me: nada de esto bloquea una venta.

Nota importante de Meta: un texto libre solo se entrega si el cliente escribió al
negocio en las últimas 24 h; fuera de esa ventana Meta exige plantillas
aprobadas. Un rechazo de ese tipo queda como envío "fallido" con el detalle.
"""

import json
import logging
import urllib.error
import urllib.request
from uuid import uuid4

from django.conf import settings

logger = logging.getLogger(__name__)
TIMEOUT = 15


class ErrorWhatsApp(Exception):
    """El proveedor rechazó el mensaje o no respondió."""


def disponible():
    return bool(settings.WHATSAPP_CLOUD_TOKEN and settings.WHATSAPP_CLOUD_PHONE_ID)


def enviar_texto(telefono, texto):
    """Envía `texto` al `telefono` (solo dígitos, con indicativo). Devuelve el id del mensaje."""
    url = f'https://graph.facebook.com/{settings.WHATSAPP_CLOUD_API_VERSION}/{settings.WHATSAPP_CLOUD_PHONE_ID}/messages'
    cuerpo = json.dumps({'messaging_product': 'whatsapp', 'to': telefono, 'type': 'text',
                         'text': {'body': texto[:4000], 'preview_url': False}}).encode()
    req = urllib.request.Request(url, data=cuerpo, method='POST', headers={
        'Authorization': f'Bearer {settings.WHATSAPP_CLOUD_TOKEN}', 'Content-Type': 'application/json'})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:          # noqa: S310 — URL fija de Meta
            datos = json.loads(r.read().decode() or '{}')
    except urllib.error.HTTPError as exc:
        try:
            detalle = json.loads(exc.read().decode()).get('error', {}).get('message', '')
        except Exception:  # noqa: BLE001
            detalle = ''
        raise ErrorWhatsApp(f'WhatsApp rechazó el mensaje ({exc.code}): {detalle}'.strip()) from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise ErrorWhatsApp(f'No se pudo contactar a WhatsApp: {exc}') from exc
    mensajes = datos.get('messages') or []
    if not mensajes:
        raise ErrorWhatsApp('WhatsApp no confirmó el envío.')
    return mensajes[0].get('id', '')


def _solicitar_factura(ruta, *, datos=None, tipo=None):
    url = f'https://graph.facebook.com/{settings.WHATSAPP_CLOUD_API_VERSION}/{ruta}'
    headers = {'Authorization': f'Bearer {settings.WHATSAPP_CLOUD_TOKEN}'}
    if tipo:
        headers['Content-Type'] = tipo
    solicitud = urllib.request.Request(url, data=datos, headers=headers)
    try:
        with urllib.request.urlopen(solicitud, timeout=TIMEOUT) as respuesta:
            resultado = json.load(respuesta)
    except urllib.error.HTTPError as exc:
        raise ErrorWhatsApp(f'Meta rechazó la operación de factura (HTTP {exc.code}).') from exc
    except (OSError, ValueError) as exc:
        raise ErrorWhatsApp('No se pudo completar la comunicación con Meta.') from exc
    if not isinstance(resultado, dict):
        raise ErrorWhatsApp('Meta devolvió una respuesta de factura inválida.')
    return resultado


def verificar_remitente_factura(remitente):
    from .documentos import normalizar_telefono

    if not remitente:
        raise ErrorWhatsApp('Registra un número principal válido en Configuración → WhatsApp.')
    if not disponible() or not settings.WHATSAPP_CLOUD_INVOICE_TEMPLATE:
        raise ErrorWhatsApp('Configura el token, el identificador del número y la plantilla de factura de Meta.')
    phone_id = settings.WHATSAPP_CLOUD_PHONE_ID
    if not phone_id.isascii() or not phone_id.isdigit():
        raise ErrorWhatsApp('El identificador del número en Meta es inválido.')
    perfil = _solicitar_factura(f'{phone_id}?fields=display_phone_number')
    if normalizar_telefono(perfil.get('display_phone_number')) != remitente:
        raise ErrorWhatsApp('El número principal de Configuración no coincide con el remitente registrado en Meta.')
    return phone_id


def enviar_factura(telefono, remitente, pdf, nombre_archivo):
    phone_id = verificar_remitente_factura(remitente)
    limite = uuid4().hex
    separador = f'--{limite}\r\n'.encode()
    cuerpo = b''.join([
        separador, b'Content-Disposition: form-data; name="messaging_product"\r\n\r\nwhatsapp\r\n',
        separador, b'Content-Disposition: form-data; name="type"\r\n\r\napplication/pdf\r\n',
        separador, b'Content-Disposition: form-data; name="file"; filename="factura.pdf"\r\n',
        b'Content-Type: application/pdf\r\n\r\n', pdf, f'\r\n--{limite}--\r\n'.encode(),
    ])
    media = _solicitar_factura(f'{phone_id}/media', datos=cuerpo, tipo=f'multipart/form-data; boundary={limite}')
    media_id = media.get('id')
    if not media_id:
        raise ErrorWhatsApp('Meta no confirmó la carga del PDF.')
    mensaje = {
        'messaging_product': 'whatsapp', 'to': telefono, 'type': 'template',
        'template': {
            'name': settings.WHATSAPP_CLOUD_INVOICE_TEMPLATE,
            'language': {'code': settings.WHATSAPP_CLOUD_INVOICE_LANGUAGE},
            'components': [{
                'type': 'header',
                'parameters': [{'type': 'document', 'document': {'id': media_id, 'filename': nombre_archivo}}],
            }],
        },
    }
    resultado = _solicitar_factura(f'{phone_id}/messages', datos=json.dumps(mensaje).encode(), tipo='application/json')
    mensajes = resultado.get('messages') or []
    if not mensajes or not mensajes[0].get('id'):
        raise ErrorWhatsApp('Meta no confirmó la recepción del mensaje.')
    return mensajes[0]['id']

def enviar_plantilla_texto(telefono, plantilla, idioma, parametros):
    """Envía una plantilla de Meta con parámetros posicionales en el cuerpo."""
    cuerpo = {
        'messaging_product': 'whatsapp', 'to': telefono, 'type': 'template',
        'template': {
            'name': plantilla, 'language': {'code': idioma},
            'components': [{'type': 'body', 'parameters': [
                {'type': 'text', 'text': ' '.join(str(valor).split())}
                for valor in parametros
            ]}],
        },
    }
    respuesta = _solicitar_factura(
        f'{settings.WHATSAPP_CLOUD_PHONE_ID}/messages',
        datos=json.dumps(cuerpo).encode(), tipo='application/json',
    )
    mensajes = respuesta.get('messages') or []
    if not mensajes or not mensajes[0].get('id'):
        raise ErrorWhatsApp('Meta no confirmó la recepción del mensaje.')
    return mensajes[0]['id']

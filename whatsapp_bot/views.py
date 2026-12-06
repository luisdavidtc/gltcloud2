"""Webhook dedicado a mensajes entrantes de WhatsApp Cloud."""

import hashlib
import hmac
import json
import logging
import os
import re
import time
from uuid import uuid4

from django.conf import settings
from django.core.exceptions import RequestDataTooBig
from django.http import HttpResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods

from sales.whatsapp import disponible
from tenants.models import Empresa

from .conversacion import responder
from .transporte import enviar, redis

logger = logging.getLogger(__name__)
MAX_BYTES = 128 * 1024
TTL_PROCESO = 120
TTL_MENSAJE = 7 * 86400
TTL_CONVERSACION = 3600
LIBERAR = """
if redis.call('GET', KEYS[1]) == ARGV[1] then
    return redis.call('DEL', KEYS[1])
end
return 0
"""
FINALIZAR = """
if redis.call('GET', KEYS[1]) ~= ARGV[1] then return 0 end
redis.call('SET', KEYS[2], ARGV[2], 'EX', ARGV[3])
redis.call('SET', KEYS[1], 'done', 'EX', ARGV[4])
return 1
"""


def _mensajes(evento):
    if evento.get('object') != 'whatsapp_business_account':
        return
    for cuenta in evento.get('entry', []):
        for cambio in cuenta.get('changes', []):
            valor = cambio.get('value', {})
            if (cambio.get('field') == 'messages'
                    and valor.get('metadata', {}).get('phone_number_id') == settings.WHATSAPP_CLOUD_PHONE_ID):
                yield from valor.get('messages', [])


def _procesar(empresa, secreto, mensaje):
    identificador = mensaje.get('id', '')
    telefono = mensaje.get('from', '')
    if not (re.fullmatch(r'[0-9]{11,15}', telefono) and 0 < len(identificador) <= 255):
        return True
    marca = mensaje.get('timestamp', '')
    if not str(marca).isdigit() or not 0 <= time.time() - int(marca) <= 86400:
        return True
    tipo = mensaje.get('type')
    if tipo == 'text':
        texto = mensaje.get('text', {}).get('body', '')[:600]
        opcion = None
    elif tipo == 'interactive':
        texto = ''
        opcion = mensaje.get('interactive', {}).get('list_reply', {}).get('id')
        if not opcion:
            return True
    else:
        return True

    def clave(clase, valor):
        datos = f'{empresa.pk}:{clase}:{valor}'.encode()
        return 'glt:wa:' + hmac.new(secreto.encode(), datos, hashlib.sha256).hexdigest()

    recibido = clave('mensaje', identificador)
    conversacion = clave('contexto', telefono)
    bloqueo = clave('turno', telefono)
    turno = uuid4().hex
    if not redis('SET', bloqueo, turno, 'NX', 'EX', TTL_PROCESO):
        return False
    reclamado = False
    enviado = False
    try:
        if not redis('SET', recibido, turno, 'NX', 'EX', TTL_PROCESO):
            return redis('GET', recibido) == 'done'
        reclamado = True
        contexto = json.loads(redis('GET', conversacion) or '{}')
        respuesta, siguiente = responder(empresa, telefono, texto, opcion, contexto)
        enviar(telefono, respuesta)
        enviado = True
        return bool(redis('EVAL', FINALIZAR, 2, recibido, conversacion, turno,
                          json.dumps(siguiente), TTL_CONVERSACION, TTL_MENSAJE))
    finally:
        if reclamado and not enviado:
            redis('EVAL', LIBERAR, 1, recibido, turno)
        redis('EVAL', LIBERAR, 1, bloqueo, turno)


@csrf_exempt
@require_http_methods(['GET', 'POST'])
def webhook(request):
    secreto = os.getenv('WHATSAPP_BOT_META_APP_SECRET', '').strip()
    verificador = os.getenv('WHATSAPP_BOT_VERIFY_TOKEN', '').strip()
    if not secreto or not verificador:
        return HttpResponse(status=404)
    if request.method == 'GET':
        token = request.GET.get('hub.verify_token', '')
        if request.GET.get('hub.mode') != 'subscribe' or not hmac.compare_digest(token.encode(), verificador.encode()):
            return HttpResponse(status=403)
        return HttpResponse(request.GET.get('hub.challenge', ''), content_type='text/plain')

    longitud = request.META.get('CONTENT_LENGTH', '')
    if longitud.isdigit() and int(longitud) > MAX_BYTES:
        return HttpResponse(status=413)
    try:
        cuerpo = request.body
    except RequestDataTooBig:
        return HttpResponse(status=413)
    if len(cuerpo) > MAX_BYTES:
        return HttpResponse(status=413)
    firma = 'sha256=' + hmac.new(secreto.encode(), cuerpo, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(firma.encode(), request.headers.get('X-Hub-Signature-256', '').encode()):
        return HttpResponse(status=403)
    try:
        evento = json.loads(cuerpo)
        if not isinstance(evento, dict):
            return HttpResponse(status=400)
    except ValueError:
        return HttpResponse(status=400)

    empresa_id = os.getenv('WHATSAPP_BOT_EMPRESA_ID', '')
    if not empresa_id.isascii() or not empresa_id.isdigit() or len(empresa_id) > 18 or not disponible():
        return HttpResponse(status=503)
    empresa = Empresa.objects.filter(pk=empresa_id).first()
    if not empresa or not empresa.esta_activa:
        return HttpResponse(status=503)
    try:
        for mensaje in _mensajes(evento):
            if not _procesar(empresa, secreto, mensaje):
                return HttpResponse(status=503)
    except (AttributeError, KeyError, TypeError, ValueError, OSError) as exc:
        logger.warning('Bot WhatsApp: no se pudo procesar el evento (%s)', type(exc).__name__)
        return HttpResponse(status=503)
    return HttpResponse(status=200)

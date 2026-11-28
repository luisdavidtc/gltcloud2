from datetime import timedelta
import json
import re

from django.conf import settings
from django.core.mail import EmailMessage, get_connection
from django.core.management.base import BaseCommand
from django.db.models import F
from django.utils import timezone

from company.utils import obtener_configuracion_empresa
from sales import documentos, whatsapp
from tienda import domicilios_services as servicios
from tienda.domicilios_models import NotificacionDomicilio


MENSAJES_CLIENTE = {
    'asignado': 'Tu pedido ya tiene domiciliario asignado.',
    'hacia_cliente': 'Tu pedido va en camino.',
    'entregado': 'Tu pedido fue entregado. ¡Gracias por tu compra!',
}
ASUNTO_CLIENTE = {'asignado': 'ya tiene domiciliario', 'hacia_cliente': 'va en camino', 'entregado': 'fue entregado'}


def componer(aviso):
    """(asunto, cuerpo, parámetros de la plantilla de WhatsApp) según quién recibe el aviso."""
    evento = aviso.evento
    servicio = evento.servicio
    pedido = servicio.pedido
    numero = pedido.numero_display
    estado = evento.get_estado_display()
    if aviso.destinatario == 'cliente':
        nombre = (pedido.cliente_nombre or '').split(' ')[0]
        frase = MENSAJES_CLIENTE.get(evento.estado, estado)
        return (
            f'Tu pedido {numero} {ASUNTO_CLIENTE.get(evento.estado, estado.lower())}',
            f'Hola {nombre},\n{frase}\nSigue tu pedido aquí: {aviso.enlace}',
            [nombre, numero, frase, aviso.enlace],
        )
    if aviso.destinatario == 'despachador':
        cuerpo = [f'Pedido {numero} · {estado}', f'Domiciliario: {servicio.domiciliario}', f'Entrega: {servicio.destino}']
        if evento.nota:
            cuerpo.append(f'Nota: {evento.nota}')
        cuerpo.append(f'Gestionar: {aviso.enlace}')
        return f'Domicilios GLT · {numero} · {estado}', '\n'.join(cuerpo), None
    return (
        f'Domicilios GLT · {numero} · {estado}',
        f'Pedido {numero} · {estado}\nRecogida: {servicio.origen}\nEntrega: {servicio.destino}\nConsultar: {aviso.enlace}',
        [numero, estado, servicio.origen, servicio.destino, aviso.enlace],
    )


def _enviar_whatsapp(aviso, plantilla, parametros):
    pedido = aviso.evento.servicio.pedido
    telefono = documentos.normalizar_telefono(aviso.destino)
    phone_id = settings.WHATSAPP_CLOUD_PHONE_ID
    if not whatsapp.disponible() or not re.fullmatch(r'[0-9]+', phone_id) or not plantilla or not telefono:
        raise RuntimeError('Faltan datos de WhatsApp Business.')
    remitente = obtener_configuracion_empresa(pedido.empresa)['whatsapp_cfg'].numero_principal
    numero = documentos.normalizar_telefono(remitente)
    perfil = whatsapp._solicitar_factura(f'{phone_id}?fields=display_phone_number')
    if not numero or documentos.normalizar_telefono(perfil.get('display_phone_number')) != numero:
        raise RuntimeError('El remitente de Meta no coincide con el número de la empresa.')
    resultado = whatsapp._solicitar_factura(f'{phone_id}/messages', tipo='application/json', datos=json.dumps({
        'messaging_product':'whatsapp','to':telefono,'type':'template',
        'template':{'name':plantilla,'language':{'code':settings.DOMICILIOS_WHATSAPP_IDIOMA},
                    'components':[{'type':'body','parameters':[
                        {'type':'text','text':str(valor)} for valor in parametros
                    ]}]},
    }).encode())
    if not resultado.get('messages'):
        raise RuntimeError('Meta no confirmó la aceptación del mensaje.')


def enviar_aviso(aviso):
    pedido = aviso.evento.servicio.pedido
    asunto, cuerpo, parametros = componer(aviso)
    if aviso.canal == 'correo':
        conexion = get_connection(timeout=15)
        if conexion.__class__.__module__ in {
            'django.core.mail.backends.console','django.core.mail.backends.dummy','django.core.mail.backends.filebased',
        }:
            raise RuntimeError('Configura un servidor de correo real.')
        correo = obtener_configuracion_empresa(pedido.empresa)['correo_cfg'].correo_remitente or None
        mensaje = EmailMessage(asunto, cuerpo, from_email=correo, to=[aviso.destino], connection=conexion)
        if mensaje.send() != 1:
            raise RuntimeError('El servicio de correo no aceptó el mensaje.')
        return
    if aviso.destinatario == 'cliente':
        _enviar_whatsapp(aviso, servicios.plantilla_whatsapp_cliente(), parametros)
    elif aviso.destinatario == 'repartidor':
        _enviar_whatsapp(aviso, settings.DOMICILIOS_WHATSAPP_PLANTILLA, parametros)
    else:
        raise RuntimeError('Este destinatario solo recibe avisos por correo.')


class Command(BaseCommand):
    help = 'Procesa los avisos pendientes de Domicilios GLT con reintentos.'

    def handle(self, *args, **options):
        ahora = timezone.now()
        pendientes = NotificacionDomicilio.objects.filter(enviada__isnull=True, intentos__lt=5, disponible_desde__lte=ahora)
        for pk in list(pendientes.order_by('pk').values_list('pk',flat=True)[:100]):
            if not pendientes.filter(pk=pk).update(intentos=F('intentos')+1, disponible_desde=ahora+timedelta(minutes=5)):
                continue
            aviso = NotificacionDomicilio.objects.select_related('evento__servicio__pedido__empresa').get(pk=pk)
            try:
                enviar_aviso(aviso)
            except Exception as exc:
                aviso.error = str(exc)[:300] if isinstance(exc, (RuntimeError, whatsapp.ErrorWhatsApp)) else type(exc).__name__
                aviso.disponible_desde = timezone.now() + timedelta(minutes=2 ** aviso.intentos)
                aviso.save(update_fields=['error','disponible_desde'])
            else:
                aviso.enviada = timezone.now()
                aviso.error = ''
                aviso.save(update_fields=['enviada','error'])

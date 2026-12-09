"""Guías propias y datos públicos de pago del pedido."""
from decimal import Decimal
from io import BytesIO
import base64
import re
from secrets import randbelow

from django.db import IntegrityError, transaction

from .guias_models import GuiaEnvio


def predeterminados(pedido):
    empresa = pedido.empresa
    tienda = getattr(empresa, 'tienda_config', None)
    return {
        'envia_nombre': tienda.nombre_visible if tienda else empresa.nombre_comercial,
        'envia_direccion': (tienda.direccion_contacto if tienda else '') or empresa.direccion,
        'envia_ciudad': empresa.ciudad,
        'envia_telefono': (tienda.telefono_contacto if tienda else '') or empresa.telefono,
        'envia_documento': empresa.nit,
        'recibe_nombre': pedido.cliente_nombre, 'recibe_documento': pedido.cliente_documento,
        'recibe_telefono': pedido.cliente_telefono, 'recibe_direccion': pedido.direccion_entrega,
        'recibe_ciudad': pedido.ciudad_entrega, 'recibe_barrio': pedido.barrio_entrega,
        'observaciones': pedido.notas_cliente, 'fecha_estimada': pedido.fecha_entrega_estimada,
        'cantidad_paquetes': 1,
    }


@transaction.atomic
def generar_interna(pedido, usuario, origen=None):
    from .models import PedidoOnline

    pedido = PedidoOnline.objects.select_for_update().select_related('empresa').get(pk=pedido.pk)
    if pedido.tipo_entrega != PedidoOnline.Entrega.ENVIO or pedido.estado == PedidoOnline.Estado.CANCELADO:
        raise ValueError('La guía interna requiere un pedido de envío activo.')
    datos = predeterminados(pedido)
    if origen:
        datos.update(envia_ciudad=origen.ciudad, envia_direccion=origen.direccion)
    datos.update(tipo_paquete='Caja de cartón', cobro='pedido')
    datos = {clave: str(valor) for clave, valor in datos.items() if valor not in (None, '')}
    existente = pedido.guias_envio.filter(interna=True).first()
    if existente:
        return existente
    for _ in range(12):
        codigo = str(100_000_000_000 + randbelow(900_000_000_000))
        try:
            with transaction.atomic():
                guia = GuiaEnvio.objects.create(pedido=pedido, interna=True, datos=datos, codigo_interno=codigo)
        except IntegrityError:
            if not GuiaEnvio.objects.filter(codigo_interno=codigo).exists():
                raise
        else:
            pedido.eventos.create(
                estado_anterior=pedido.estado, estado_nuevo=pedido.estado, usuario=usuario,
                nota=f'Guía interna generada: {guia.numero}',
            )
            return guia
    raise ValueError('No se pudo reservar un número de guía. Intenta de nuevo.')


def pagado(pedido):
    return pedido.estado_pago == 'aprobado' or bool(pedido.venta and pedido.venta.estado == 'completada')


def recaudo(pedido, datos):
    if pedido.estado == pedido.Estado.CANCELADO:
        return 'Pedido cancelado · No recaudar', None
    if pagado(pedido):
        return 'Pagado · No recaudar', Decimal('0')
    if datos.get('cobro') == 'contraentrega' and datos.get('monto_recaudo'):
        return 'CONTRAENTREGA', Decimal(datos['monto_recaudo'])
    if datos.get('cobro') == 'sin_recaudo':
        return 'Sin recaudo por la transportadora', None
    return 'Pago pendiente · Recaudo sin confirmar', None


def barras_code128(numero):
    """PNG de alto contraste con zona de silencio para impresión térmica."""
    if not re.fullmatch(r'[ -~]{1,40}', numero or ''):
        return ''
    from PIL import Image, ImageDraw
    from reportlab.graphics.barcode.code128 import Code128

    codigo = Code128(numero)
    codigo.validate()
    codigo.encode()
    barras = codigo.decompose()
    escala, silencio, alto = 4, 40, 160
    ancho = sum(ord(tramo.lower()) - ord('a') + 1 for tramo in barras) * escala
    imagen = Image.new('1', (ancho + 2 * silencio, alto), color=1)
    dibujo = ImageDraw.Draw(imagen)
    x = silencio
    for tramo in barras:
        ancho_tramo = (ord(tramo.lower()) - ord('a') + 1) * escala
        if tramo.isupper():
            dibujo.rectangle((x, 0, x + ancho_tramo - 1, alto - 1), fill=0)
        x += ancho_tramo
    salida = BytesIO()
    imagen.save(salida, format='PNG')
    return base64.b64encode(salida.getvalue()).decode('ascii')

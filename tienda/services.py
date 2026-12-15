"""
Reglas de negocio de la Tienda Online. Todo lo que toca inventario o ventas
pasa por aquí (las vistas solo validan entrada y llaman a estas funciones).

Ciclo de vida de un pedido y su relación con inventario y ventas
----------------------------------------------------------------
    PENDIENTE ──► CONFIRMADO ──► EN_PREPARACION ──► LISTO ──► ENVIADO ──► ENTREGADO
        │             │               │               │          │
        └─────────────┴───────────────┴───────────────┴──────────┴──► CANCELADO

* Al crear el pedido (PENDIENTE) el stock se descuenta de
  `ProductoEmpresa.stock` con un UPDATE condicional (`stock >= cantidad`),
  atómico en SQLite y PostgreSQL: dos compradores simultáneos no pueden
  llevarse la misma última unidad. Eso ya es la "reserva".
* CANCELADO devuelve las unidades UNA sola vez (`stock_reservado`).
  No se puede cancelar un pedido que ya tiene venta registrada: en ese caso la
  anulación se hace desde Ventas (`sales.sale_void`), que ya devuelve el stock.
* Pago en línea: el pedido nace PENDIENTE con `estado_pago=pendiente` y un
  vencimiento (`pago_vence_en`). Si la pasarela aprueba el pago pasa solo a
  CONFIRMADO; si vence sin pagarse se CANCELA y el stock vuelve (ver
  `liberar_pedidos_vencidos`). Un pago aprobado tras el vencimiento reactiva el
  pedido si aún hay existencias, o queda marcado para reembolso.
* La venta definitiva (`sales.Sale`) se registra con `facturar_pedido`, solo
  si el pedido está ENTREGADO, hay caja abierta y aún no tiene venta. No
  descuenta stock (ya se descontó al reservar) y no se puede repetir.
"""

import logging
import secrets
from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.core.mail import get_connection, send_mail
from django.urls import reverse
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from types import SimpleNamespace

from django.core.files.storage import default_storage
from django.db.models import Count, F, Q, Sum
from django.utils import timezone

from inventory import services as inventory_services
from inventory.models import ProductoEmpresa, TipoIVA
from . import cifrado
from .pagos import wompi
from .models import (
    PagoOnline, PagoWebhook, PedidoOnline, PedidoOnlineEvento, PedidoOnlineItem, TiendaBanner, TiendaCategoriaDestacada,
    TiendaConfig, TiendaProductoDestacado, TiendaProductoImagen,
)

logger = logging.getLogger(__name__)

CODIGO_MODULO = 'tienda_online'
MAX_UNIDADES_POR_LINEA = 99
STOCK_BAJO = 5
MAX_LINEAS_POR_PEDIDO = 50
MEDIO_MANUAL = 'manual'
MEDIO_EN_LINEA = 'en_linea'
MAX_INTENTOS_PAGO = 5

Estado = PedidoOnline.Estado

TRANSICIONES = {
    Estado.PENDIENTE: (Estado.CONFIRMADO, Estado.CANCELADO),
    Estado.CONFIRMADO: (Estado.EN_PREPARACION, Estado.CANCELADO),
    Estado.EN_PREPARACION: (Estado.LISTO, Estado.ENTREGADO, Estado.CANCELADO),
    Estado.LISTO: (Estado.ENVIADO, Estado.ENTREGADO, Estado.CANCELADO),
    Estado.ENVIADO: (Estado.ENTREGADO, Estado.CANCELADO),
    Estado.ENTREGADO: (),
    Estado.CANCELADO: (),
}


class TiendaError(ValueError):
    """Error de negocio con un mensaje apto para mostrarse al usuario."""


# ---------------------------------------------------------------- disponibilidad

def _licencia_vencida(empresa):
    """Aplica la licencia SaaS sin modificar el estado desde la tienda."""
    from tenants.saas_services import licencia_de

    licencia = licencia_de(empresa)
    if licencia is not None:
        return licencia.solo_lectura
    suscripcion = empresa.suscripciones.order_by('-fecha_creacion').first()
    if suscripcion is None:
        return False
    if suscripcion.estado == suscripcion.Estado.VENCIDA:
        return True
    return bool(
        suscripcion.estado in (suscripcion.Estado.PRUEBA, suscripcion.Estado.ACTIVA)
        and suscripcion.fecha_fin is not None
        and suscripcion.fecha_fin < timezone.now()
    )


def modulo_activo(empresa):
    from core.modulos import empresa_tiene_modulo
    return empresa_tiene_modulo(empresa, CODIGO_MODULO)


def tienda_disponible(empresa, config=None):
    """True si la tienda PÚBLICA de `empresa` puede atender: módulo activado
    por el Superadministrador, empresa activa, licencia vigente y tienda
    abierta por la propia empresa."""
    if empresa is None or not empresa.esta_activa or not modulo_activo(empresa):
        return False
    if _licencia_vencida(empresa):
        return False
    config = config or TiendaConfig.objects.filter(empresa=empresa).first()
    return bool(config and config.publicada)


# ---------------------------------------------------------------- catálogo

def razones_no_publicable(pe):
    """Motivos por los que un `ProductoEmpresa` marcado como visible aún no
    aparece (o no se puede comprar) en la tienda. Lista vacía = publicable."""
    razones = []
    if not pe.activo:
        razones.append('Producto inactivo en esta empresa')
    if pe.precio_venta is None or pe.precio_venta <= 0:
        razones.append('Sin precio de venta')
    if not pe.bajo_pedido and pe.stock <= 0:
        razones.append('Sin existencias')
    return razones


def disponibilidad(pe):
    """Estado visible al cliente, sin exponer el stock exacto."""
    if pe.bajo_pedido:
        return 'bajo_pedido'
    if pe.stock < 1:
        return 'agotado'
    if pe.stock <= STOCK_BAJO:
        return 'pocas'
    return 'disponible'


def limite_unidades(pe):
    return MAX_UNIDADES_POR_LINEA if pe.bajo_pedido else min(int(pe.stock), MAX_UNIDADES_POR_LINEA)


def productos_publicados(empresa):
    """Queryset de `ProductoEmpresa` publicables de ESTA empresa. Nunca se
    consulta por otra empresa: el filtro `empresa=` es obligatorio."""
    qs = (
        ProductoEmpresa.objects
        .filter(empresa=empresa, activo=True, visible_en_tienda=True, precio_venta__gt=0)
        .filter(Q(stock__gt=0) | Q(dias_entrega_bajo_pedido__isnull=False))
        .select_related('producto', 'producto__categoria')
    )
    return qs.order_by('producto__nombre', 'producto_id')


# ---------------------------------------------------------------- portada y temas
# Solo LECTURA. Los temas reciben estos resultados ya resueltos; ninguno consulta
# productos, precios ni stock por su cuenta.

MAX_CATEGORIAS_INICIO = 12
LIMITE_BLOQUE_PRODUCTOS = 8
MAX_BANNERS = {'principal': 5, 'secundario': 3, 'promocional': 3}


def categorias_con_productos(empresa):
    """Categorías que tienen al menos un producto publicado en ESTA empresa,
    con `total` = cuántos (para filtros)."""
    from inventory.models import Category
    disponibles = productos_publicados(empresa).order_by()
    return (
        Category.objects.filter(productos__disponibilidad__in=disponibles)
        .annotate(total=Count(
            'productos__disponibilidad',
            filter=Q(productos__disponibilidad__in=disponibles), distinct=True,
        )).order_by('nombre')
    )


def _imagenes_por_categoria(empresa):
    """URL de la foto de un producto publicado por categoría (el más reciente
    con imagen). Así las categorías muestran fotos reales sin configurar nada."""
    qs = (
        productos_publicados(empresa)
        .exclude(producto__imagen='').exclude(producto__imagen__isnull=True)
        .order_by('-fecha_habilitado', '-id')
        .values_list('producto__categoria_id', 'producto__imagen')
    )
    imagenes = {}
    for categoria_id, nombre in qs:
        imagenes.setdefault(categoria_id, default_storage.url(nombre))
    return imagenes


def categorias_inicio(empresa, config=None):
    """Categorías para el bloque visual del inicio: las que la empresa eligió
    (en su orden) que sigan teniendo productos; si no eligió ninguna, las
    primeras por nombre, para que el tema funcione sin configurar nada.
    Cada una trae `imagen_url` (la suya, o la de un producto real)."""
    disponibles = {c.pk: c for c in categorias_con_productos(empresa)}
    automaticas = _imagenes_por_categoria(empresa)
    elegidas = [
        (d.categoria_id, d.imagen)
        for d in TiendaCategoriaDestacada.objects.filter(empresa=empresa).order_by('orden', 'id')
        if d.categoria_id in disponibles
    ]
    if elegidas:
        resultado = []
        for pk, imagen in elegidas:
            cat = disponibles[pk]
            cat.imagen_url = imagen.url if imagen else automaticas.get(pk, '')
            resultado.append(cat)
    else:
        resultado = list(disponibles.values())
        for cat in resultado:
            cat.imagen_url = automaticas.get(cat.pk, '')
    return resultado[:MAX_CATEGORIAS_INICIO]


def novedades(empresa, config, limite=LIMITE_BLOQUE_PRODUCTOS):
    """Los productos publicados más recientemente habilitados."""
    qs = productos_publicados(empresa)
    return list(qs.order_by('-fecha_habilitado', '-id')[:limite])


def destacados(empresa, config, limite=LIMITE_BLOQUE_PRODUCTOS):
    """Productos que la empresa marcó como destacados (en su orden), solo si
    siguen siendo publicables. Sin selección → lista vacía (el tema omite el bloque)."""
    ids = list(
        TiendaProductoDestacado.objects.filter(empresa=empresa)
        .order_by('orden', 'id').values_list('producto_empresa_id', flat=True)
    )
    if not ids:
        return []
    publicables = {
        pe.pk: pe for pe in
        productos_publicados(empresa).filter(pk__in=ids)
    }
    return [publicables[i] for i in ids if i in publicables][:limite]


def banners_inicio(empresa, config=None):
    """Banners activos de la empresa agrupados por posición. Si no cargó
    ningún banner principal pero tenía el banner único de la tienda anterior
    (`TiendaConfig.banner`), ese se usa como principal."""
    grupos = {'principal': [], 'secundario': [], 'promocional': []}
    for b in TiendaBanner.objects.filter(empresa=empresa, activo=True).order_by('orden', 'id'):
        if b.posicion in grupos and len(grupos[b.posicion]) < MAX_BANNERS[b.posicion]:
            grupos[b.posicion].append(b)
    config = config or TiendaConfig.para_empresa(empresa)
    if not grupos['principal'] and config.banner:
        grupos['principal'].append(SimpleNamespace(
            imagen=config.banner, titulo=config.eslogan, subtitulo='', texto_boton='', enlace='',
        ))
    return grupos


ORDENES = {
    'nombre': ('producto__nombre', 'producto_id'),
    'recientes': ('-fecha_habilitado', '-id'),
    'precio_asc': ('precio_venta', 'producto__nombre', 'producto_id'),
    'precio_desc': ('-precio_venta', 'producto__nombre', 'producto_id'),
}
ETIQUETAS_ORDEN = (
    ('nombre', 'Nombre (A-Z)'), ('recientes', 'Más recientes'),
    ('precio_asc', 'Precio: menor a mayor'), ('precio_desc', 'Precio: mayor a menor'),
)


def ordenar_productos(qs, clave):
    """Ordena un listado con una lista blanca; una clave desconocida se ignora."""
    campos = ORDENES.get(clave)
    return qs.order_by(*campos) if campos else qs


def relacionados(empresa, config, pe, limite=4):
    """Otros productos publicados de la MISMA categoría y de la misma empresa."""
    qs = productos_publicados(empresa).exclude(pk=pe.pk)
    qs = qs.filter(producto__categoria_id=pe.producto.categoria_id)
    return list(qs.order_by('-fecha_habilitado', '-id')[:limite])


def beneficios(config):
    """Franja de beneficios de la tienda, derivada SOLO de lo que la empresa
    tiene configurado (recogida, envío, WhatsApp, pagos). No inventa promesas."""
    items = []
    if config.permite_recogida:
        items.append({'icono': 'bi-shop', 'titulo': 'Recoge en tienda',
                      'texto': config.direccion_contacto or 'Retira tu pedido cuando esté listo.'})
    if config.permite_envio:
        items.append({'icono': 'bi-truck', 'titulo': 'Envío a domicilio',
                      'texto': 'Coordinamos la entrega de tu pedido.'})
    if config.whatsapp_contacto:
        items.append({'icono': 'bi-whatsapp', 'titulo': 'Atención por WhatsApp', 'texto': config.whatsapp_contacto})
    if config.instrucciones_pago:
        items.append({'icono': 'bi-credit-card', 'titulo': 'Formas de pago',
                      'texto': 'Consulta las opciones al finalizar tu pedido.'})
    items.append({'icono': 'bi-box-seam', 'titulo': 'Existencias al día',
                  'texto': 'Ves solo lo que realmente tenemos disponible.'})
    return items[:4]


def restaurar_tema(config):
    """Devuelve la APARIENCIA al valor del tema: paleta, tipografía y bloques.
    No toca el contenido de la empresa (logo, banners, textos, contacto) ni la
    configuración comercial (apertura, entrega, pagos)."""
    config.usar_colores_del_tema = True
    config.tipografia = 'tema'
    for campo in (
        'mostrar_barra_superior', 'mostrar_contacto_encabezado', 'mostrar_categorias_inicio',
        'mostrar_destacados', 'mostrar_novedades',
    ):
        setattr(config, campo, True)
    config.save(update_fields=[
        'usar_colores_del_tema', 'tipografia', 'mostrar_barra_superior', 'mostrar_contacto_encabezado',
        'mostrar_categorias_inicio', 'mostrar_destacados', 'mostrar_novedades', 'fecha_actualizacion',
    ])
    return config


# ---------------------------------------------------------------- fotos de producto
MAX_FOTOS_EXTRA = 8


def galeria(empresa, producto):
    """URLs de las fotos del producto en la tienda de ESTA empresa: primero la
    principal del inventario y después las adicionales, en su orden."""
    urls = []
    if producto.imagen:
        urls.append(producto.imagen.url)
    urls.extend(
        f.imagen.url for f in TiendaProductoImagen.objects.filter(empresa=empresa, producto=producto)
    )
    return urls


def imagenes_alternas(empresa_id, producto_ids):
    """`{producto_id: url}` con la primera foto adicional de cada producto (la
    que las tarjetas muestran al pasar el mouse). Una sola consulta."""
    alternas = {}
    qs = TiendaProductoImagen.objects.filter(empresa_id=empresa_id, producto_id__in=list(producto_ids))
    for foto in qs.order_by('orden', 'id'):
        alternas.setdefault(foto.producto_id, foto.imagen.url)
    return alternas



# ---------------------------------------------------------------- pedidos

def _evento(pedido, anterior, nuevo, usuario=None, nota=''):
    PedidoOnlineEvento.objects.create(
        pedido=pedido, estado_anterior=anterior, estado_nuevo=nuevo,
        usuario=usuario if getattr(usuario, 'pk', None) else None, nota=nota[:255],
    )


def _notificar_nuevo_pedido(pedido, destinatario, enlace_admin):
    try:
        ruta = reverse('tienda:pedido_detalle', args=[pedido.pk])
        base = settings.TIENDA_ADMIN_BASE_URL or settings.DOMICILIOS_BASE_URL
        if base:
            enlace = f'{base.rstrip("/")}{ruta}'
        else:
            enlace = enlace_admin(ruta) if enlace_admin else ruta
        productos = '\n'.join(
            f'- {item.cantidad} × {item.nombre}' for item in pedido.items.order_by('pk')
        )
        cuerpo = (
            f'Pedido: {pedido.numero_display}\n'
            f'Cliente: {pedido.cliente_nombre}\n'
            f'Total: ${pedido.total:,.2f}\n\n'
            f'Productos:\n{productos}\n\n'
            f'Detalle del pedido: {enlace}'
        )
        send_mail(
            f'Nuevo pedido online {pedido.numero_display}', cuerpo,
            settings.DEFAULT_FROM_EMAIL, [destinatario],
            connection=get_connection(timeout=10),
        )
    except Exception:
        logger.exception('No se pudo enviar el aviso del pedido online %s', pedido.pk)


@transaction.atomic
def crear_pedido(empresa, lineas, datos, clave=None, *, enlace_admin=None):
    """Crea un pedido online y reserva el stock.

    `lineas`: {producto_id: cantidad}. `datos`: dict con cliente_nombre,
    cliente_telefono, tipo_entrega, etc. `clave`: token de idempotencia del
    formulario (un reenvío devuelve el pedido ya creado).

    Devuelve `(pedido, creado)`. Lanza `TiendaError` si algo no cuadra; en ese
    caso la transacción se revierte completa (ni pedido ni stock cambian).
    """
    clave = (clave or '').strip()[:64] or None
    if clave:
        existente = PedidoOnline.objects.filter(empresa=empresa, clave_idempotencia=clave).first()
        if existente:
            return existente, False

    config = TiendaConfig.objects.select_for_update().filter(empresa=empresa).first()
    if config is None or not tienda_disponible(empresa, config):
        raise TiendaError('La tienda no está disponible en este momento.')

    medio = datos.get('medio_pago') or MEDIO_MANUAL
    if medio not in (MEDIO_MANUAL, MEDIO_EN_LINEA):
        raise TiendaError('Medio de pago inválido.')
    if medio == MEDIO_EN_LINEA and not config.pago_en_linea_disponible:
        raise TiendaError('El pago en línea no está disponible en este momento.')
    if medio == MEDIO_MANUAL and config.pago_en_linea_disponible and not config.pago_manual_permitido:
        raise TiendaError('Esta tienda solo recibe pagos en línea.')
    # Antes de comprobar existencias se liberan las reservas de pagos vencidos.
    liberar_pedidos_vencidos(empresa)

    tipo = datos.get('tipo_entrega') or PedidoOnline.Entrega.RECOGIDA
    if tipo == PedidoOnline.Entrega.RECOGIDA and not config.permite_recogida:
        raise TiendaError('La recogida en tienda no está disponible.')
    if tipo == PedidoOnline.Entrega.ENVIO and not config.permite_envio:
        raise TiendaError('El envío a domicilio no está disponible.')
    if tipo not in PedidoOnline.Entrega.values:
        raise TiendaError('Tipo de entrega inválido.')

    from .domicilios_services import configuracion_activa, validar_entrega

    reparto = configuracion_activa(empresa)
    zona = None
    if reparto:
        try:
            zona = validar_entrega(reparto, datos)
        except ValidationError as exc:
            raise TiendaError(' '.join(exc.messages)) from exc

    lineas = {int(pid): int(cant) for pid, cant in (lineas or {}).items() if int(cant) > 0}
    if not lineas:
        raise TiendaError('Tu carrito está vacío.')
    if len(lineas) > MAX_LINEAS_POR_PEDIDO:
        raise TiendaError('Demasiados productos distintos en un solo pedido.')

    # Consecutivo por empresa (config bloqueada hasta el final de la transacción).
    config.ultimo_numero_pedido += 1
    config.save(update_fields=['ultimo_numero_pedido'])

    try:
        with transaction.atomic():
            pedido = PedidoOnline.objects.create(
                empresa=empresa, numero=config.ultimo_numero_pedido, clave_idempotencia=clave,
                tipo_entrega=tipo, medio_pago=medio,
                estado_pago='pendiente' if medio == MEDIO_EN_LINEA else 'no_aplica',
                pago_vence_en=(timezone.now() + timedelta(minutes=config.minutos_pago)) if medio == MEDIO_EN_LINEA else None,
                cliente_nombre=datos['cliente_nombre'], cliente_documento=datos.get('cliente_documento', ''),
                cliente_telefono=datos['cliente_telefono'], cliente_email=datos.get('cliente_email', ''),
                direccion_entrega=datos.get('direccion_entrega', ''), ciudad_entrega=datos.get('ciudad_entrega', ''),
                notas_cliente=datos.get('notas_cliente', ''),
                barrio_entrega=datos.get('barrio_entrega', '') if zona else '',
                latitud_entrega=datos.get('latitud_entrega') if zona else None,
                longitud_entrega=datos.get('longitud_entrega') if zona else None,
                tarifa_domicilio=zona.tarifa if zona else 0,
            )
    except IntegrityError:
        # Doble envío concurrente con la misma clave: gana el primero.
        existente = PedidoOnline.objects.filter(empresa=empresa, clave_idempotencia=clave).first() if clave else None
        if existente:
            return existente, False
        raise

    # Precio y existencias SIEMPRE se leen de la base de datos, nunca del
    # navegador. Se recorre en orden de id para evitar interbloqueos.
    publicables = {
        pe.producto_id: pe
        for pe in ProductoEmpresa.objects.select_for_update(of=('self',)).select_related('producto').filter(
            empresa=empresa, producto_id__in=list(lineas), activo=True,
            visible_en_tienda=True, precio_venta__gt=0,
        ).order_by('producto_id')
    }
    subtotal = Decimal('0')
    for producto_id in sorted(lineas):
        cantidad = min(lineas[producto_id], MAX_UNIDADES_POR_LINEA)
        pe = publicables.get(producto_id)
        if pe is None:
            raise TiendaError('Uno de los productos de tu carrito ya no está disponible.')
        if not pe.bajo_pedido:
            reservadas = (
                ProductoEmpresa.objects.filter(pk=pe.pk, empresa=empresa, stock__gte=cantidad)
                .update(stock=F('stock') - cantidad)
            )
            if not reservadas:
                raise TiendaError(f'No hay existencias suficientes de "{pe.producto.nombre}".')
            inventory_services.registrar_movimiento_tras_update(
                pe.pk, -cantidad, 'tienda', documento=pedido.numero_display, detalle='Pedido de tienda online',
            )
        linea = (pe.precio_venta * cantidad).quantize(Decimal('0.01'))
        PedidoOnlineItem.objects.create(
            pedido=pedido, producto=pe.producto, nombre=pe.producto.nombre[:150],
            codigo=pe.producto.codigo[:50], cantidad=cantidad,
            precio_unitario=pe.precio_venta, subtotal=linea,
            dias_entrega_bajo_pedido=pe.dias_entrega_bajo_pedido,
        )
        subtotal += linea

    from sales.cupones import aplicar_cupon

    try:
        cupon, descuento, productos, documento = aplicar_cupon(
            empresa, datos.get('cupon_codigo'),
            [(item.producto, item.subtotal) for item in pedido.items.select_related('producto')],
            pedido.cliente_documento, redimir=True,
        )
    except ValueError as exc:
        raise TiendaError(str(exc)) from exc
    pedido.subtotal = subtotal
    pedido.total = subtotal
    if cupon is not None:
        pedido.cupon_codigo = cupon.codigo
        pedido.cupon_porcentaje = cupon.porcentaje
        pedido.cupon_documento = documento
        pedido.cupon_productos = productos
        pedido.cupon_descuento = descuento
        pedido.total -= descuento
    pedido.stock_reservado = True
    pedido.save(update_fields=['subtotal', 'total', 'cupon_codigo', 'cupon_porcentaje', 'cupon_documento', 'cupon_productos',
                               'cupon_descuento', 'stock_reservado', 'fecha_actualizacion'])
    _evento(pedido, '', Estado.PENDIENTE, nota='Pedido recibido desde la tienda online')
    destinatario = (config.email_contacto or empresa.email or '').strip()
    if destinatario:
        transaction.on_commit(lambda: _notificar_nuevo_pedido(pedido, destinatario, enlace_admin))
    return pedido, True


def _devolver_stock(pedido):
    for item in pedido.items.filter(dias_entrega_bajo_pedido__isnull=True).select_related('producto'):
        pe = item.producto.para_empresa(pedido.empresa)
        ProductoEmpresa.objects.filter(pk=pe.pk).update(stock=F('stock') + item.cantidad)
        inventory_services.registrar_movimiento_tras_update(
            pe.pk, item.cantidad, 'tienda_devolucion', documento=pedido.numero_display,
            detalle='Pedido de tienda cancelado: el stock regresa',
        )


@transaction.atomic
def cambiar_estado(pedido_id, empresa, nuevo, usuario=None, nota='', *, desde_domicilio=False):
    """Cambia el estado respetando `TRANSICIONES`. Cancelar devuelve el stock
    una única vez. El pedido se busca SIEMPRE dentro de `empresa`."""
    pedido = PedidoOnline.objects.select_for_update().get(pk=pedido_id, empresa=empresa)
    if (not desde_domicilio and nuevo in (Estado.ENVIADO, Estado.ENTREGADO, Estado.CANCELADO)
            and pedido.domicilios.filter(abierto=True).exists()):
        raise TiendaError('Actualiza o cancela el servicio desde Solicitar recogida.')
    if nuevo not in PedidoOnline.Estado.values:
        raise TiendaError('Estado inválido.')
    if nuevo not in TRANSICIONES[pedido.estado]:
        raise TiendaError(
            f'No se puede pasar de "{pedido.get_estado_display()}" a '
            f'"{PedidoOnline.Estado(nuevo).label}".'
        )
    if nuevo == Estado.ENVIADO and pedido.tipo_entrega != PedidoOnline.Entrega.ENVIO:
        raise TiendaError('Solo los pedidos con envío a domicilio pueden marcarse como Enviado.')
    if pedido.medio_pago == MEDIO_EN_LINEA and pedido.estado_pago != 'aprobado' and nuevo != Estado.CANCELADO:
        raise TiendaError(
            'Este pedido es de pago en línea y todavía no está pagado. '
            'Espera la aprobación del pago o cancélalo.'
        )
    if nuevo == Estado.CANCELADO and pedido.medio_pago == MEDIO_EN_LINEA and pedido.estado_pago == 'aprobado':
        nota = (nota + ' ' if nota else '') + '⚠ Pedido pagado en línea: reembolsa el pago desde tu panel de Wompi.'

    if nuevo == Estado.CANCELADO:
        if pedido.venta_id:
            raise TiendaError(
                'Este pedido ya tiene una venta registrada. Anula la venta desde Ventas '
                '(eso devuelve el stock) en lugar de cancelar el pedido.'
            )
        if pedido.stock_reservado:
            _devolver_stock(pedido)
            pedido.stock_reservado = False

    anterior = pedido.estado
    pedido.estado = nuevo
    pedido.save(update_fields=['estado', 'stock_reservado', 'fecha_actualizacion'])
    _evento(pedido, anterior, nuevo, usuario, nota)
    return pedido


def _cliente_para(pedido):
    """Cliente del ERP para la venta: se reutiliza por documento (dentro de la
    empresa) o se crea uno nuevo. Sin documento se usa `WEB-<número>`."""
    from clients.models import Client

    documento = (pedido.cliente_documento or f'WEB-{pedido.numero:06d}')[:30]
    cliente = Client.objects.filter(empresa=pedido.empresa, documento=documento).first()
    if cliente:
        return cliente
    return Client.objects.create(
        empresa=pedido.empresa, nombre=pedido.cliente_nombre[:150], documento=documento,
        celular=pedido.cliente_telefono, email=pedido.cliente_email,
        ciudad=pedido.ciudad_entrega, direccion=pedido.direccion_entrega,
    )


@transaction.atomic
def facturar_pedido(pedido_id, empresa, usuario, metodo_pago_id):
    """Registra la venta definitiva (`sales.Sale`) de un pedido ENTREGADO.

    NO toca el stock (ya se descontó al reservar). Reutiliza la numeración de
    factura, los pagos y el registro en caja de las ventas presenciales.
    Idempotente: un pedido con venta nunca genera otra.
    """
    from cashregister import services as cashregister_services
    from company.models import PaymentMethod
    from sales.models import Sale, SaleItem
    from sales.views import _crear_pagos_de_venta

    pedido = PedidoOnline.objects.select_for_update().get(pk=pedido_id, empresa=empresa)
    if pedido.venta_id:
        raise TiendaError('Este pedido ya tiene una venta registrada.')
    if pedido.estado != Estado.ENTREGADO:
        raise TiendaError('Solo se puede registrar la venta de un pedido Entregado.')
    if not pedido.stock_reservado:
        raise TiendaError('El pedido no tiene stock reservado; revisa su historial antes de facturarlo.')

    sesion = cashregister_services.caja_abierta_de(usuario, empresa)
    if sesion is None:
        raise TiendaError('Debes abrir una caja antes de registrar la venta.')

    if pedido.medio_pago == MEDIO_EN_LINEA:
        if pedido.estado_pago != 'aprobado':
            raise TiendaError('El pago en línea de este pedido no está aprobado; no se puede registrar la venta.')
        # El dinero ya entró por la pasarela: no puede registrarse como efectivo en caja.
        metodo = metodo_pago_en_linea(empresa)
    else:
        metodo = PaymentMethod.objects.filter(pk=metodo_pago_id, company__empresa=empresa, activo=True).first()
    if metodo is None:
        raise TiendaError('Selecciona un método de pago válido.')
    if metodo.codigo == 'credito':
        raise TiendaError('Los pedidos online no se pueden registrar a crédito.')

    venta = Sale(
        empresa=empresa, cliente=_cliente_para(pedido), vendedor=usuario, sesion_caja=sesion,
        estado=Sale.Estado.COMPLETADA, observaciones=f'Pedido tienda online {pedido.numero_display}',
        cupon_codigo=pedido.cupon_codigo, cupon_productos=pedido.cupon_productos,
        cupon_documento=pedido.cupon_documento,
        descuento_porcentaje=0 if pedido.cupon_productos else pedido.cupon_porcentaje,
        descuento_valor=pedido.cupon_descuento,
    )
    venta.save()
    venta.asignar_numero_factura()

    for item in pedido.items.select_related('producto'):
        producto = item.producto
        pe = producto.para_empresa(empresa)
        iva = producto.impuesto_venta_porcentaje if producto.tipo_iva_venta == TipoIVA.GRAVADO else Decimal('0')
        SaleItem(
            venta=venta, producto=producto, cantidad=item.cantidad,
            precio_unitario=item.precio_unitario, precio_compra=pe.precio_compra,
            descuento=Decimal('0'), iva_porcentaje=iva, movio_inventario=not item.bajo_pedido,
        ).save()

    venta.recalcular()
    try:
        pagos = _crear_pagos_de_venta(venta, empresa, [str(metodo.pk)], [str(venta.total)])
    except ValueError as exc:
        raise TiendaError(str(exc)) from exc
    venta.metodo_pago = pagos[0].metodo_pago.codigo
    venta.save(update_fields=['metodo_pago'])
    cashregister_services.registrar_venta_en_caja(venta)

    pedido.venta = venta
    pedido.save(update_fields=['venta', 'fecha_actualizacion'])
    _evento(pedido, pedido.estado, pedido.estado, usuario, f'Venta {venta.numero} registrada')
    return venta


# ---------------------------------------------------------------- pago en línea

def metodo_pago_en_linea(empresa):
    """`PaymentMethod` "Pago en línea" de la empresa (no afecta la caja física).
    Se crea si no existe; es el que usa la venta de un pedido pagado por la pasarela."""
    from company.models import Company, PaymentMethod

    metodo, _ = PaymentMethod.objects.get_or_create(
        company=Company.para_empresa(empresa), codigo='wompi',
        defaults={'nombre': 'Pago en línea (Wompi)', 'afecta_caja': False, 'icono': '💳', 'activo': True},
    )
    if not metodo.activo or metodo.afecta_caja:
        metodo.activo, metodo.afecta_caja = True, False
        metodo.save(update_fields=['activo', 'afecta_caja'])
    return metodo


_PAGO_ABIERTO = ('pendiente', 'rechazado', 'anulado')


def liberar_pedidos_vencidos(empresa=None, ahora=None):
    """Cancela los pedidos de pago en línea que no se pagaron a tiempo y devuelve su stock.
    Idempotente y seguro de ejecutar muchas veces (se llama al crear pedidos y desde
    el comando `expirar_pedidos_sin_pago`). Devuelve cuántos liberó."""
    ahora = ahora or timezone.now()
    vencidos = PedidoOnline.objects.filter(
        medio_pago=MEDIO_EN_LINEA, estado=Estado.PENDIENTE, estado_pago__in=_PAGO_ABIERTO,
        pago_vence_en__lt=ahora,
    )
    if empresa is not None:
        vencidos = vencidos.filter(empresa=empresa)
    liberados = 0
    for pk in list(vencidos.values_list('pk', flat=True)[:500]):
        with transaction.atomic():
            pedido = PedidoOnline.objects.select_for_update().select_related('empresa').filter(pk=pk).first()
            if pedido is None or pedido.estado != Estado.PENDIENTE or pedido.estado_pago not in _PAGO_ABIERTO:
                continue   # alguien lo pagó o lo cambió mientras tanto
            cambiar_estado(
                pedido.pk, pedido.empresa, Estado.CANCELADO,
                nota='Pago en línea no recibido a tiempo: pedido cancelado y stock liberado',
            )
            PedidoOnline.objects.filter(pk=pk).update(estado_pago='expirado')
            liberados += 1
    return liberados


@transaction.atomic
def iniciar_pago(pedido_id, empresa, url_retorno):
    """Crea un intento de pago y devuelve `(pago, url_de_la_pasarela)`.
    El monto SIEMPRE sale del pedido guardado, nunca del navegador."""
    pedido = PedidoOnline.objects.select_for_update().get(pk=pedido_id, empresa=empresa)
    config = TiendaConfig.objects.filter(empresa=empresa).first()
    if pedido.medio_pago != MEDIO_EN_LINEA:
        raise TiendaError('Este pedido no es de pago en línea.')
    if pedido.estado_pago == 'aprobado':
        raise TiendaError('Este pedido ya está pagado.')
    if pedido.estado != Estado.PENDIENTE:
        raise TiendaError('Este pedido ya no admite pago en línea.')
    ahora = timezone.now()
    if pedido.pago_vence_en and pedido.pago_vence_en < ahora:
        raise TiendaError('El tiempo para pagar este pedido venció. Haz un nuevo pedido.')
    if config is None or not config.pago_en_linea_disponible:
        raise TiendaError('El pago en línea no está disponible en este momento.')
    intentos = pedido.pagos.count()
    if intentos >= MAX_INTENTOS_PAGO:
        raise TiendaError('Alcanzaste el máximo de intentos de pago. Comunícate con la tienda.')

    referencia = f'GLT{empresa.pk}-{pedido.numero}-{intentos + 1}-{secrets.token_hex(3)}'
    pago = PagoOnline.objects.create(
        empresa=empresa, pedido=pedido, proveedor=config.proveedor_pago, referencia=referencia,
        monto=pedido.total,
    )
    pedido.estado_pago = 'pendiente'
    pedido.pago_vence_en = ahora + timedelta(minutes=config.minutos_pago)   # tiempo completo para pagar
    pedido.save(update_fields=['estado_pago', 'pago_vence_en', 'fecha_actualizacion'])
    url = wompi.url_checkout(
        config.wompi_llave_publica, cifrado.descifrar(config.wompi_secreto_integridad),
        referencia, pedido.total, url_retorno,
        cliente={'email': pedido.cliente_email, 'nombre': pedido.cliente_nombre, 'telefono': pedido.cliente_telefono},
    )
    return pago, url


def _reservar_stock(pedido):
    """Vuelve a descontar el stock de un pedido cancelado (todo o nada)."""
    punto = transaction.savepoint()
    for item in pedido.items.filter(dias_entrega_bajo_pedido__isnull=True).select_related('producto'):
        pe = item.producto.para_empresa(pedido.empresa)
        if not ProductoEmpresa.objects.filter(pk=pe.pk, stock__gte=item.cantidad).update(stock=F('stock') - item.cantidad):
            transaction.savepoint_rollback(punto)
            return False
        inventory_services.registrar_movimiento_tras_update(
            pe.pk, -item.cantidad, 'tienda', documento=pedido.numero_display,
            detalle='Pedido de tienda reactivado tras pago aprobado',
        )
    transaction.savepoint_commit(punto)
    return True


def _marcar_pagado(pedido, pago):
    if pedido.estado_pago == 'aprobado':
        _evento(pedido, pedido.estado, pedido.estado,
                nota=f'⚠ Segundo pago aprobado ({pago.referencia}): reembolsa uno desde Wompi.')
        return
    anterior = pedido.estado
    pedido.estado_pago = 'aprobado'
    pedido.pago_aprobado_en = timezone.now()
    detalle = f'ref. {pago.referencia}' + (f', {pago.metodo}' if pago.metodo else '')
    if pedido.estado == Estado.PENDIENTE:
        pedido.estado = Estado.CONFIRMADO
        nota = f'Pago aprobado en línea ({detalle}). Pedido confirmado automáticamente.'
    elif pedido.estado == Estado.CANCELADO:
        if _reservar_stock(pedido):
            pedido.estado, pedido.stock_reservado = Estado.CONFIRMADO, True
            nota = f'Pago aprobado después del vencimiento ({detalle}). Pedido reactivado: aún había existencias.'
        else:
            nota = (f'⚠ Pago aprobado DESPUÉS de cancelar y sin existencias para reactivar ({detalle}). '
                    'Reembolsa el pago desde tu panel de Wompi.')
    else:
        nota = f'Pago aprobado en línea ({detalle}).'
    pedido.save(update_fields=['estado_pago', 'pago_aprobado_en', 'estado', 'stock_reservado', 'fecha_actualizacion'])
    _evento(pedido, anterior, pedido.estado, nota=nota)


@transaction.atomic
def registrar_resultado_pago(empresa, tx):
    """Aplica el resultado de una transacción de la pasarela. Idempotente.

    Se busca el intento por `referencia` DENTRO de `empresa`, se exige que monto
    y moneda coincidan con el pedido (si no, NO se aprueba) y un pago aprobado
    nunca se degrada. Devuelve `(pago | None, resultado)`."""
    tx = tx or {}
    pago = PagoOnline.objects.select_for_update().filter(empresa=empresa, referencia=str(tx.get('reference') or '')).first()
    if pago is None:
        return None, 'referencia desconocida'
    pedido = PedidoOnline.objects.select_for_update().get(pk=pago.pedido_id)
    try:
        centavos = int(tx.get('amount_in_cents'))
    except (TypeError, ValueError):
        return pago, 'monto inválido'
    if centavos != wompi.a_centavos(pago.monto) or (tx.get('currency') or wompi.MONEDA) != pago.moneda:
        pago.estado = PagoOnline.Estado.ERROR
        pago.nota = f'Monto no coincide: esperado {wompi.a_centavos(pago.monto)}, recibido {centavos}'[:255]
        pago.save(update_fields=['estado', 'nota', 'fecha_actualizacion'])
        _evento(pedido, pedido.estado, pedido.estado, nota='⚠ La pasarela reportó un monto distinto al del pedido; no se aprobó.')
        return pago, 'monto no coincide'
    if pago.estado == PagoOnline.Estado.APROBADO:
        return pago, 'ya aprobado'
    nuevo = wompi.estado_interno(tx.get('status'))
    pago.transaccion_id = str(tx.get('id') or '')[:80]
    pago.metodo = str(tx.get('payment_method_type') or '')[:30]
    pago.estado = nuevo
    pago.save(update_fields=['transaccion_id', 'metodo', 'estado', 'fecha_actualizacion'])
    if nuevo == PagoOnline.Estado.APROBADO:
        _marcar_pagado(pedido, pago)
    elif nuevo in (PagoOnline.Estado.RECHAZADO, PagoOnline.Estado.ANULADO, PagoOnline.Estado.ERROR) \
            and pedido.estado_pago != 'aprobado':
        pedido.estado_pago = 'anulado' if nuevo == PagoOnline.Estado.ANULADO else 'rechazado'
        pedido.save(update_fields=['estado_pago', 'fecha_actualizacion'])
        _evento(pedido, pedido.estado, pedido.estado, nota=f'Pago {pago.get_estado_display().lower()} en la pasarela.')
    return pago, nuevo


def procesar_evento_wompi(empresa, config, evento, checksum_cabecera=None):
    """Valida y aplica un evento (webhook). Devuelve True si la firma es válida
    (aunque el evento se ignore); False si hay que rechazarlo."""
    evento = evento if isinstance(evento, dict) else {}
    tx = ((evento.get('data') or {}).get('transaction')) or {}
    valida = wompi.verificar_evento(evento, cifrado.descifrar(config.wompi_secreto_eventos), checksum_cabecera)
    registro = PagoWebhook.objects.create(
        empresa=empresa, proveedor='wompi', evento=str(evento.get('event') or '')[:40],
        transaccion_id=str(tx.get('id') or '')[:80], referencia=str(tx.get('reference') or '')[:64],
        estado_recibido=str(tx.get('status') or '')[:20], firma_valida=valida,
    )
    if not valida:
        registro.resultado = 'firma inválida'
        registro.save(update_fields=['resultado'])
        return False
    if evento.get('event') != 'transaction.updated':
        registro.resultado = 'evento ignorado'
    else:
        _, resultado = registrar_resultado_pago(empresa, tx)
        registro.resultado = resultado[:120]
    registro.save(update_fields=['resultado'])
    return True


def sincronizar_pago(empresa, config, pedido, transaccion_id):
    """Al volver el cliente de la pasarela: confirma la transacción CON Wompi (no
    con lo que diga el navegador) y la aplica solo si pertenece a ESTE pedido.
    Devuelve 'ok' | 'ajena' | 'no_disponible'."""
    tx = wompi.consultar_transaccion(config.wompi_llave_publica, transaccion_id)
    if not tx:
        return 'no_disponible'
    if not PagoOnline.objects.filter(empresa=empresa, pedido=pedido, referencia=str(tx.get('reference') or '')).exists():
        return 'ajena'
    registrar_resultado_pago(empresa, tx)
    return 'ok'


# ---------------------------------------------------------------- estadísticas

def estadisticas(empresa):
    pedidos = PedidoOnline.objects.filter(empresa=empresa)
    por_estado = {e: 0 for e in PedidoOnline.Estado.values}
    for fila in pedidos.values('estado').annotate(n=Count('id')):
        por_estado[fila['estado']] = fila['n']
    vigentes = pedidos.exclude(estado=Estado.CANCELADO)
    return {
        'por_estado': por_estado,
        'total_pedidos': pedidos.count(),
        'pedidos_abiertos': pedidos.exclude(estado__in=(Estado.ENTREGADO, Estado.CANCELADO)).count(),
        'monto_vigente': vigentes.aggregate(t=Sum('total'))['t'] or Decimal('0'),
        'monto_facturado': pedidos.filter(venta__isnull=False).aggregate(t=Sum('total'))['t'] or Decimal('0'),
        'productos_visibles': ProductoEmpresa.objects.filter(empresa=empresa, visible_en_tienda=True).count(),
        'productos_publicados': productos_publicados(empresa).count(),
    }

"""
Capa de presentación de la tienda: arma lo que las plantillas de un tema
necesitan (estilo, plantillas, menú) sin tocar reglas comerciales.

La comparten la tienda pública y la vista previa del administrador, para que
lo que se ve en la previa sea exactamente lo que verá el cliente.
"""

from datetime import timedelta
from decimal import Decimal
from types import SimpleNamespace

from django.urls import reverse
from django.utils import timezone

from . import services, temas


def contexto_tema(config, empresa, tema_codigo=None):
    """Contexto común de cualquier página de la tienda. `tema_codigo` solo se
    usa en la vista previa del administrador; en la tienda pública el tema
    sale SIEMPRE de la configuración de la empresa resuelta por el slug."""
    tema = temas.obtener_tema(tema_codigo or config.tema)
    redes = [
        (nombre, icono, url) for nombre, icono, url in (
            ('Instagram', 'bi-instagram', config.instagram_url),
            ('Facebook', 'bi-facebook', config.facebook_url),
            ('TikTok', 'bi-tiktok', config.tiktok_url),
        ) if url
    ]
    whatsapp = ''.join(ch for ch in (config.whatsapp_contacto or '') if ch.isdigit())
    return {
        'tema': tema,
        'tema_dir': tema.plantillas,
        'estilo': temas.estilo_efectivo(config, tema),
        'categorias_menu': list(services.categorias_con_productos(empresa)),
        'redes': redes,
        'whatsapp_numero': whatsapp,
        'beneficios': services.beneficios(config),
        'url_catalogo': reverse('tienda_publica:catalogo', args=[empresa.slug]) + '?ver=catalogo',
    }


def anotar_productos(pes, slug, previa=False):
    """Agrega a cada `ProductoEmpresa` lo que pintan las tarjetas: estado de
    disponibilidad, enlaces y segunda foto. No modifica nada en base de datos."""
    lista = list(pes)
    alternas = {}
    if lista and getattr(lista[0], 'empresa_id', None):
        alternas = services.imagenes_alternas(lista[0].empresa_id, [pe.producto_id for pe in lista])
    limite_nuevo = timezone.now() - timedelta(days=21)
    for pe in lista:
        pe.disponibilidad = services.disponibilidad(pe)
        pe.es_nuevo = bool(getattr(pe, 'fecha_habilitado', None) and pe.fecha_habilitado >= limite_nuevo)
        foto_adicional = alternas.get(pe.producto_id, '')
        foto_principal = pe.producto.imagen
        pe.imagen_tarjeta = foto_principal.url if foto_principal else foto_adicional
        pe.imagen_alterna = foto_adicional if foto_principal else ''
        if previa:
            pe.url_producto = '#'
        else:
            pe.url_producto = reverse('tienda_publica:producto', args=[slug, pe.producto_id])
            pe.url_agregar = reverse('tienda_publica:carrito_agregar', args=[slug, pe.producto_id])
    return pes


def datos_de_ejemplo():
    """(categorías, productos) ficticios SOLO para la vista previa de una
    empresa que aún no publica productos. Nunca se guardan ni se usan en la
    tienda pública."""
    categorias = [
        SimpleNamespace(pk=i, nombre=nombre, total=n, imagen_url='')
        for i, (nombre, n) in enumerate(
            (('Categoría de ejemplo 1', 12), ('Categoría de ejemplo 2', 8), ('Categoría de ejemplo 3', 5),
             ('Categoría de ejemplo 4', 9), ('Categoría de ejemplo 5', 3), ('Categoría de ejemplo 6', 7)), 1)
    ]
    productos = []
    for i, (precio, stock) in enumerate(((89900, 20), (129900, 3), (45000, 12), (219000, 0), (59900, 8),
                                         (159000, 15), (34900, 4), (99000, 9)), 1):
        productos.append(SimpleNamespace(
            pk=i, producto_id=i, stock=stock, precio_venta=Decimal(precio),
            producto=SimpleNamespace(
                nombre=f'Producto de ejemplo {i}', marca='Marca', modelo='', imagen=None,
                categoria=categorias[(i - 1) % len(categorias)],
            ),
            es_nuevo=i in (1, 4), bajo_pedido=False,
        ))
    return categorias, productos

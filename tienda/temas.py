"""
Registro de temas visuales de la tienda online.

Un tema es SOLO presentación: una carpeta de plantillas
(`templates/tienda/temas/<codigo>/`), una hoja de estilos
(`static/tienda/css/tema_<codigo>.css`) y una paleta/tipografía por defecto.
Ningún tema consulta productos, precios, stock ni pedidos: todo eso llega ya
resuelto desde `views_public.py` y `services.py`, igual para todos.

Para agregar un tema nuevo basta con: (1) una entrada en `TEMAS`, (2) su carpeta
de plantillas con `header.html`, `footer.html`, `inicio.html` y `catalogo.html`,
(3) su CSS. No hay que tocar vistas ni servicios.

Roles de color (iguales en todos los temas, la empresa puede cambiarlos):
* `primario`   → acciones y acentos (botones, precios, enlaces activos).
* `secundario` → estructura oscura (encabezado, pie, textos fuertes).
* `acento`     → detalle decorativo del tema; si la empresa personaliza sus
                 colores, el acento pasa a ser su color principal.
"""

from dataclasses import dataclass

TEMA_PREDETERMINADO = 'comercial'

FUENTES = {
    'moderna': ('"Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif', None),
    'clasica': ('Georgia, "Iowan Old Style", "Times New Roman", serif', None),
    'redondeada': ('"Trebuchet MS", "Segoe UI", Verdana, sans-serif', None),
}


@dataclass(frozen=True)
class Tema:
    codigo: str
    nombre: str
    descripcion: str
    primario: str
    secundario: str
    acento: str
    fuente: str
    fuente_titulos: str
    icono: str  # bootstrap-icons, para la tarjeta de selección

    @property
    def plantillas(self):
        return f'tienda/temas/{self.codigo}'

    @property
    def css(self):
        return f'tienda/css/tema_{self.codigo}.css'


_SANS = '"Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif'

TEMAS = {
    t.codigo: t for t in (
        Tema(
            'comercial', 'Comercial dinámico',
            'Encabezado oscuro, buscador amplio, barra de navegación de color, categorías circulares '
            'y banners de varios tamaños. Pensado para vender mucho y rápido.',
            primario='#d90429', secundario='#111111', acento='#d90429',
            fuente=_SANS, fuente_titulos=_SANS, icono='bi-lightning-charge',
        ),
        Tema(
            'minimalista', 'Minimalista premium',
            'Fondo claro, mucho aire y navegación discreta. La fotografía del producto es la protagonista.',
            primario='#1c1c1c', secundario='#1c1c1c', acento='#b08d57',
            fuente='"Avenir Next", "Helvetica Neue", Helvetica, Arial, sans-serif',
            fuente_titulos='"Avenir Next", "Helvetica Neue", Helvetica, Arial, sans-serif',
            icono='bi-circle',
        ),
        Tema(
            'industrial', 'Industrial y mayorista',
            'Diseño técnico con búsqueda protagonista, filtros laterales claros y fichas de producto '
            'pensadas para repuestos, herramientas y distribución.',
            primario='#f2a900', secundario='#1b232b', acento='#f2a900',
            fuente=_SANS, fuente_titulos='"Arial Narrow", "Roboto Condensed", "Segoe UI", Arial, sans-serif',
            icono='bi-tools',
        ),
        Tema(
            'lifestyle', 'Catálogo lifestyle',
            'Portada editorial con banners grandes, categorías visuales y bloques promocionales '
            'para productos de consumo.',
            primario='#3a5a40', secundario='#2b2d42', acento='#e9b44c',
            fuente=_SANS, fuente_titulos='"Avenir Next", "Trebuchet MS", "Segoe UI", Arial, sans-serif',
            icono='bi-bag-heart',
        ),
        Tema(
            'editorial', 'Editorial',
            'Tipografía Jost, tonos crema y una portada editorial con categorías circulares.',
            primario='#1c1c1c', secundario='#1c1c1c', acento='#ead6a5',
            fuente='"Jost", sans-serif', fuente_titulos='"Jost", sans-serif',
            icono='bi-journal-text',
        ),
        Tema(
            'haircare', 'Haircare premium',
            'Portada editorial, retratos cálidos y productos destacados sobre rosa suave.',
            primario='#201914', secundario='#201914', acento='#e8a0b8',
            fuente=_SANS, fuente_titulos='Georgia, serif', icono='bi-stars',
        ),
        Tema(
            'origen', 'Origen',
            'Tema colombiano contemporáneo con tipografía Jost, tonos cálidos y favoritos.',
            primario='#141414', secundario='#141414', acento='#f5f0e8',
            fuente='"Jost", sans-serif', fuente_titulos='"Jost", sans-serif',
            icono='bi-bag-heart',
        ),
    )
}


def lista_temas():
    return list(TEMAS.values())


def obtener_tema(codigo):
    """Tema por código; cualquier valor desconocido cae al predeterminado."""
    return TEMAS.get(codigo) or TEMAS[TEMA_PREDETERMINADO]


def tema_valido(codigo):
    return codigo in TEMAS


def _luminancia(hex_color):
    r, g, b = (int(hex_color[i:i + 2], 16) / 255 for i in (1, 3, 5))

    def lin(c):
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    return 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b)


def texto_sobre(hex_color):
    """Blanco o casi negro, el que dé más contraste sobre `hex_color`."""
    try:
        return '#ffffff' if _luminancia(hex_color) < 0.40 else '#14181c'
    except (ValueError, IndexError, TypeError):
        return '#ffffff'


def color_legible_sobre_blanco(hex_color, alternativa):
    """`hex_color` si se lee bien sobre fondo blanco (precios, enlaces); si no, `alternativa`."""
    try:
        return hex_color if _luminancia(hex_color) < 0.30 else alternativa
    except (ValueError, IndexError, TypeError):
        return alternativa


def estilo_efectivo(config, tema):
    """Variables CSS finales de la tienda de UNA empresa.

    Los colores ya vienen validados como `#rrggbb` por `COLOR_HEX`, y la
    tipografía sale de una lista cerrada, así que es seguro volcarlos en un
    `<style>` sin riesgo de inyección.
    """
    if config.usar_colores_del_tema:
        primario, secundario, acento = tema.primario, tema.secundario, tema.acento
    else:
        primario, secundario, acento = config.color_primario, config.color_secundario, config.color_primario
    fuente, fuente_titulos = tema.fuente, tema.fuente_titulos
    if config.tipografia in FUENTES:
        fuente = fuente_titulos = FUENTES[config.tipografia][0]
    return {
        'primario': primario, 'secundario': secundario, 'acento': acento,
        'sobre_primario': texto_sobre(primario), 'sobre_secundario': texto_sobre(secundario),
        'sobre_acento': texto_sobre(acento),
        'precio': color_legible_sobre_blanco(primario, secundario),
        'fuente': fuente, 'fuente_titulos': fuente_titulos,
    }

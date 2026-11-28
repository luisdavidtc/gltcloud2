"""Documento visual validado. Los bloques solo contienen datos de presentación."""

import re
from urllib.parse import urlsplit
from uuid import uuid4

from . import temas

COMPONENTES = {
    'encabezado': 'Encabezado y menú', 'logo': 'Logotipo', 'banner': 'Banner', 'carrusel': 'Carrusel',
    'texto': 'Texto', 'imagen': 'Imagen', 'boton': 'Botón', 'categorias': 'Categorías',
    'destacados': 'Productos destacados', 'catalogo': 'Catálogo', 'promociones': 'Promociones',
    'marcas': 'Marcas', 'testimonio': 'Testimonio', 'contacto': 'Contacto',
    'social': 'Redes sociales', 'pie': 'Pie de página', 'suscripcion': 'Suscripción', 'whatsapp': 'WhatsApp',
}
PLANTILLAS = {
    'ropa': ('Ropa', '#67384f', 'lifestyle'), 'tecnologia': ('Tecnología', '#1753c7', 'comercial'),
    'calzado': ('Calzado', '#a53f24', 'lifestyle'), 'belleza': ('Belleza', '#843a6d', 'minimalista'),
    'supermercado': ('Supermercado', '#25613c', 'comercial'), 'repuestos': ('Repuestos', '#284d68', 'industrial'),
    'general': ('Productos generales', '#1753c7', 'comercial'),
}
COLORES = ('principal', 'secundario', 'fondo', 'color_texto', 'color_boton', 'superficie')
ENUMS = {
    'fuente': ['moderna', 'clasica', 'redondeada'],
    'alineacion': ['izquierda', 'centro', 'derecha'],
    'layout': ['cuadricula', 'lista', 'imagen_izquierda', 'imagen_derecha', 'completo', 'encabezado_centrado', 'encabezado_compacto'],
    'sombra': ['ninguna', 'suave', 'media'],
    'botones': ['solido', 'contorno', 'pildora'],
    'tarjetas': ['plana', 'borde', 'elevada'],
}
NUMEROS = {
    'ancho': (280, 1800), 'alto': (0, 800), 'espacio': (0, 96), 'margen': (0, 96),
    'radio': (0, 48), 'borde': (0, 8), 'tamano': (12, 32), 'titulos': (18, 72), 'columnas': (1, 6),
}
CONTENIDO = {'titulo': 120, 'texto': 1500, 'imagen': 450, 'enlace': 450, 'boton': 60}
ID = re.compile(r'[a-z0-9-]{1,48}\Z')
HEX = re.compile(r'#[0-9a-fA-F]{6}\Z')


def url_segura(valor):
    if not valor:
        return True
    if any(c.isspace() or ord(c) < 32 or c == '\\' for c in valor):
        return False
    if valor.startswith('/'):
        return not valor.startswith('//')
    try:
        url = urlsplit(valor)
        return url.scheme == 'https' and bool(url.hostname) and not url.username and not url.password
    except ValueError:
        return False


def propiedades(datos, *, contenido=False):
    if not isinstance(datos, dict):
        raise ValueError('Propiedades inválidas.')
    for clave, valor in datos.items():
        if clave in COLORES:
            valido = isinstance(valor, str) and HEX.fullmatch(valor)
        elif clave in ENUMS:
            valido = isinstance(valor, str) and valor in ENUMS[clave]
        elif clave in NUMEROS:
            minimo, maximo = NUMEROS[clave]
            valido = type(valor) is int and minimo <= valor <= maximo
        elif contenido and clave in CONTENIDO:
            valido = isinstance(valor, str) and len(valor) <= CONTENIDO[clave]
            if valido and clave in ('imagen', 'enlace'):
                valido = url_segura(valor)
        else:
            valido = False
        if not valido:
            raise ValueError(f'Propiedad inválida: {clave}.')
    return datos


def validar(documento):
    if not isinstance(documento, dict) or set(documento) != {'tema', 'estilo', 'paginas'}:
        raise ValueError('El documento de diseño es inválido.')
    if not isinstance(documento['tema'], str) or not temas.tema_valido(documento['tema']):
        raise ValueError('Tema inválido.')
    propiedades(documento['estilo'])
    paginas = documento['paginas']
    if not isinstance(paginas, list) or not 1 <= len(paginas) <= 12:
        raise ValueError('Incluye entre 1 y 12 páginas.')
    nombres, bloques = set(), set()
    for pagina in paginas:
        if not isinstance(pagina, dict) or set(pagina) != {'slug', 'nombre', 'bloques'}:
            raise ValueError('Página inválida.')
        slug, nombre = pagina['slug'], pagina['nombre']
        if not isinstance(slug, str) or not ID.fullmatch(slug) or slug in nombres:
            raise ValueError('Identificador de página inválido o repetido.')
        if not isinstance(nombre, str) or not 1 <= len(nombre.strip()) <= 80:
            raise ValueError('Escribe el nombre de cada página.')
        nombres.add(slug)
        if not isinstance(pagina['bloques'], list) or len(pagina['bloques']) > 40:
            raise ValueError('Cada página admite hasta 40 bloques.')
        for bloque in pagina['bloques']:
            if not isinstance(bloque, dict) or set(bloque) != {'id', 'tipo', 'props', 'responsive'}:
                raise ValueError('Bloque inválido.')
            if not isinstance(bloque['id'], str) or not ID.fullmatch(bloque['id']) or bloque['id'] in bloques:
                raise ValueError('Identificador de bloque inválido o repetido.')
            if not isinstance(bloque['tipo'], str) or bloque['tipo'] not in COMPONENTES:
                raise ValueError('Componente no permitido.')
            bloques.add(bloque['id'])
            propiedades(bloque['props'], contenido=True)
            if not isinstance(bloque['responsive'], dict) or set(bloque['responsive']) - {'tablet', 'movil'}:
                raise ValueError('Vista adaptable inválida.')
            for ajustes in bloque['responsive'].values():
                propiedades(ajustes)
    if 'inicio' not in nombres:
        raise ValueError('El diseño requiere una página de inicio.')
    return documento


def plantilla(codigo):
    nombre, color, tema = PLANTILLAS[codigo]
    layouts = {
        'ropa': ['banner', 'categorias', 'destacados', 'imagen', 'social'],
        'tecnologia': ['carrusel', 'categorias', 'destacados', 'marcas', 'catalogo'],
        'calzado': ['banner', 'destacados', 'categorias', 'promociones'],
        'belleza': ['banner', 'destacados', 'testimonio', 'social'],
        'supermercado': ['carrusel', 'promociones', 'categorias', 'catalogo'],
        'repuestos': ['categorias', 'catalogo', 'marcas', 'contacto'],
        'general': ['banner', 'categorias', 'destacados', 'catalogo'],
    }
    bloques = [
        {'id': uuid4().hex, 'tipo': tipo, 'props': {}, 'responsive': {}}
        for tipo in ['encabezado', *layouts[codigo], 'pie']
    ]
    columnas = 3 if codigo in ('ropa', 'belleza', 'calzado') else 4
    return {'tema': tema, 'estilo': {'principal': color, 'fuente': 'moderna', 'columnas': columnas},
            'paginas': [{'slug': 'inicio', 'nombre': 'Inicio', 'bloques': bloques}]}

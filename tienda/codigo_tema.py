"""HTML publicable y CSS limitado a la portada editable."""
import re

import bleach
import tinycss2
from bleach.css_sanitizer import ALLOWED_CSS_PROPERTIES
from django.template.loader import render_to_string
from django.utils.html import format_html_join
from django.utils.safestring import mark_safe

BLOQUE = re.compile(r'<hr data-bloque="(productos|imagen-portada|boton-catalogo)">')
SELECTOR = re.compile(r'(?:[a-zA-Z][\w-]*|\.[a-zA-Z_][\w-]*|\*|[ >+:~-]|:[a-z-]+)+')
MEDIA = re.compile(r'\((?:min|max)-width:\s*\d{1,4}px\)', re.IGNORECASE)
FUNCIONES_CSS = {'rgb', 'rgba', 'hsl', 'hsla', 'calc', 'min', 'max', 'clamp',
                 'linear-gradient', 'radial-gradient', 'repeat', 'minmax', 'fit-content'}
PROPIEDADES = (ALLOWED_CSS_PROPERTIES - {'cursor', 'azimuth', 'speak', 'float', 'clear'}) | {
    'background', 'background-image', 'border-radius', 'box-shadow', 'gap', 'row-gap',
    'column-gap', 'display', 'grid-template-columns', 'grid-template-rows',
    'grid-column', 'grid-row', 'align-items', 'justify-content', 'align-self',
    'justify-items', 'flex-direction', 'flex-wrap', 'flex', 'object-fit', 'object-position',
    'aspect-ratio', 'letter-spacing', 'word-spacing', 'opacity', 'overflow-wrap', 'text-wrap',
    'margin', 'margin-inline', 'margin-block', 'padding', 'padding-inline', 'padding-block',
}
ETIQUETAS = {'section', 'article', 'div', 'span', 'h1', 'h2', 'h3', 'h4', 'p', 'br',
             'hr', 'a', 'img', 'strong', 'em', 'small', 'ul', 'ol', 'li', 'figure', 'figcaption'}
ATRIBUTOS = {'*': ['class', 'lang', 'aria-label'], 'a': ['href'],
             'img': ['src', 'alt', 'width', 'height', 'loading'], 'hr': ['data-bloque']}

HTML_BASE = """<section class="hc-hero">
  <hr data-bloque="imagen-portada">
  <div class="hc-hero__copy">
    <div>
      <h1>Nourish Your Hair From The Root</h1>
      <p>Organic ingredients into our formulations.</p>
    </div>
    <hr data-bloque="boton-catalogo">
  </div>
</section>
<section class="hc-editorial" lang="en">
  <p>Our products are designed to revitalize <img src="/static/tienda/img/haircare/jar-in-hand.webp" alt=""> damaged hair and promote new growth <img src="/static/tienda/img/haircare/smiling-woman.webp" alt=""> by infusing nutrient rich.</p>
</section>
<hr data-bloque="productos">"""

CSS_BASE = """/* Añade reglas para la portada. */
.hc-editorial {
  background-color: #ffffff;
}
"""


def valor_css_valido(tokens):
    return all(
        token.type in {'whitespace', 'ident', 'number', 'dimension', 'percentage', 'hash', 'string', 'literal'}
        or (token.type == 'function' and token.lower_name in FUNCIONES_CSS
            and valor_css_valido(token.arguments))
        for token in tokens
    )


def css_limitado(reglas, *, nivel=0):
    partes = []
    for regla in reglas:
        if regla.type == 'at-rule' and regla.lower_at_keyword == 'media' and nivel == 0:
            consulta = tinycss2.serialize(regla.prelude).strip()
            if regla.content is None or not MEDIA.fullmatch(consulta):
                raise ValueError('Usa @media con min-width o max-width en píxeles.')
            contenido = css_limitado(tinycss2.parse_rule_list(
                regla.content, skip_comments=True, skip_whitespace=True), nivel=1)
            partes.append(f'@media {consulta} {{ {contenido} }}')
            continue
        if regla.type != 'qualified-rule':
            raise ValueError('Regla CSS inválida o no admitida.')
        selectores = [s.strip() for s in tinycss2.serialize(regla.prelude).split(',')]
        if not all(SELECTOR.fullmatch(s) for s in selectores):
            raise ValueError('Usa selectores simples de elementos y clases.')
        declaraciones = tinycss2.parse_declaration_list(
            regla.content, skip_comments=True, skip_whitespace=True)
        for declaracion in declaraciones:
            if (declaracion.type != 'declaration' or declaracion.lower_name not in PROPIEDADES
                    or not valor_css_valido(declaracion.value)):
                raise ValueError(f'Propiedad o valor CSS no admitido: {getattr(declaracion, "name", "revisa la sintaxis")}.')
        ambito = ', '.join(f'.hc-codigo {selector}' for selector in selectores)
        partes.append(f'{ambito} {{ {tinycss2.serialize(declaraciones)} }}')
    return '\n'.join(partes)


def validar(html, css):
    if not html.strip() or len(html) > 40_000 or len(css) > 20_000:
        raise ValueError('El HTML es obligatorio. Límites: 40.000 caracteres HTML y 20.000 CSS.')
    if '<' in css or '\\' in css:
        raise ValueError('El CSS no admite etiquetas HTML ni escapes.')
    limpio = bleach.clean(html, tags=ETIQUETAS, attributes=ATRIBUTOS,
                          protocols={'https', 'http', 'mailto', 'tel'}, strip=True)
    reglas = tinycss2.parse_stylesheet(css, skip_comments=True, skip_whitespace=True)
    compilado = css_limitado(reglas)
    if '<' in compilado:
        raise ValueError('El CSS no admite etiquetas HTML.')
    return {'html': limpio, 'css': css, 'css_publico': compilado}


def renderizar(documento, contexto):
    if not documento:
        return {}
    # Los nombres de plantilla salen de esta tabla, jamás del HTML editable.
    plantillas = {
        'productos': 'tienda/temas/haircare/bloque_productos.html',
        'imagen-portada': 'tienda/temas/haircare/imagen_portada.html',
        'boton-catalogo': 'tienda/temas/haircare/boton_catalogo.html',
    }
    partes = BLOQUE.split(documento['html'])
    html = format_html_join('', '{}', (
        (mark_safe(parte) if indice % 2 == 0 else mark_safe(render_to_string(plantillas[parte], contexto)),)
        for indice, parte in enumerate(partes)
    ))
    return {'html': html, 'css': mark_safe(documento['css_publico'])}

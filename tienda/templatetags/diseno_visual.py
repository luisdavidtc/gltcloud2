from django import template
from django.utils.safestring import mark_safe

from tienda import disenador, temas

register = template.Library()


@register.filter
def fila_visual(filas, identificador):
    return filas.get(identificador, ()) if isinstance(filas, dict) else ()


@register.simple_tag
def css_diseno(documento, pagina=None):
    # Las claves, tipos y valores pasan por la lista blanca al guardar y previsualizar.
    fuentes = temas.FUENTES
    estilos = {
        'izquierda': 'left', 'centro': 'center', 'derecha': 'right',
        'ninguna': 'none', 'suave': '0 4px 16px #17233c18', 'media': '0 9px 28px #17233c30',
    }

    def reglas(props, vista=None):
        fragmentos = []
        for clave, valor in props.items():
            if clave in disenador.COLORES and disenador.HEX.fullmatch(valor):
                fragmentos.append(f'--dv-{clave}:{valor}')
            elif clave in disenador.NUMEROS and type(valor) is int:
                sufijo = '' if clave == 'columnas' else 'px'
                variable = f'{clave}-{vista}' if clave == 'columnas' and vista else clave
                fragmentos.append(f'--dv-{variable}:{valor}{sufijo}')
            elif clave in ('alineacion', 'sombra') and valor in estilos:
                fragmentos.append(f'--dv-{clave}:{estilos[valor]}')
            elif clave == 'layout':
                if valor == 'lista':
                    variable = f'columnas-{vista}' if vista else 'columnas'
                    fragmentos.append(f'--dv-{variable}:1')
                if valor in ('imagen_izquierda', 'imagen_derecha'):
                    fragmentos.append('--dv-media-columnas:1fr 1fr')
                    fragmentos.append('--dv-media-orden:' + ('-1' if valor == 'imagen_izquierda' else '1'))
                if valor == 'encabezado_centrado':
                    fragmentos.extend(['--dv-header-columnas:1fr', '--dv-header-alineacion:center'])
                if valor == 'encabezado_compacto':
                    fragmentos.extend(['--dv-header-columnas:1fr 2fr auto', '--dv-header-alineacion:start'])
                if valor == 'completo':
                    fragmentos.append('--dv-media-columnas:1fr')
            elif clave == 'botones':
                fragmentos.extend({
                    'solido': ['--dv-btn-fondo:var(--t-primario)', '--dv-btn-texto:#fff'],
                    'contorno': ['--dv-btn-fondo:transparent', '--dv-btn-texto:var(--t-primario)'],
                    'pildora': ['--dv-btn-radio:999px'],
                }.get(valor, []))
            elif clave == 'tarjetas':
                fragmentos.extend({
                    'plana': ['--dv-card-borde:0', '--dv-card-sombra:none'],
                    'borde': ['--dv-card-borde:1px solid #dbe3ef'],
                    'elevada': ['--dv-card-sombra:0 6px 18px #14223a25'],
                }.get(valor, []))
            elif clave in ('fuente', 'fuente_titulos') and valor in fuentes:
                fragmentos.append(f'--dv-{clave.replace("_", "-")}:{fuentes[valor][0]}')
            elif clave == 'aspecto':
                fragmentos.append('--dv-aspecto:' + ('4/5' if valor == 'vertical' else '1/1'))
            elif clave == 'imagen_ajuste':
                fragmentos.append('--dv-imagen-ajuste:' + ('cover' if valor == 'recortar' else 'contain'))
            elif clave in ('compra_rapida', 'etiquetas', 'segunda_foto') and valor == 'ocultar':
                fragmentos.append(f'--dv-{clave.replace("_", "-")}:none')
        return ';'.join(fragmentos)

    globales = reglas(documento['estilo'])
    salida = [f'.dv-publica{{{globales}}}']
    if pagina:
        for bloque in pagina['bloques']:
            if bloque.get('oculto') or not disenador.ID.fullmatch(bloque['id']):
                continue
            selector = f'.dv-publica [data-bloque="{bloque["id"]}"]'
            salida.append(f'{selector}{{{reglas(bloque["props"])}}}')
            for vista, media in (('tablet', '(max-width: 900px)'), ('movil', '(max-width: 560px)')):
                if vista in bloque['responsive']:
                    salida.append(f'@media {media}{{{selector}{{{reglas(bloque["responsive"][vista], vista)}}}}}')
    return mark_safe(''.join(salida))

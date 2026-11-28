"""
Utilidades genéricas compartidas por todos los reportes del módulo.

Centraliza dos cosas que se repetirían en cada reporte si no
estuvieran aquí:

1. `rango_fechas`: lee y normaliza los parámetros de fecha de la URL
   (un único día o un rango desde/hasta), con la opción de usar el
   día de hoy por defecto. Todas las vistas de reportes.py llaman a
   esta función en vez de repetir `request.GET.get('desde', ...)` en
   cada una.
2. `ordenar_lista`: ordena listas de dicts o de objetos (resultado de
   agregaciones en Python, como el reporte de Caja) a partir de un
   parámetro `?orden=campo` / `?orden=-campo` de la URL, contra una
   lista blanca de campos permitidos (nunca se ordena por un campo
   arbitrario que no esté en el whitelist, para evitar errores o
   fugas de datos).

Para QuerySets de Django (la mayoría de los reportes) se prefiere
ordenar directamente con `.order_by()` sobre un whitelist análogo
definido en cada vista, ya que es más eficiente que traer todo a
Python; `ordenar_lista` se usa solo donde el reporte ya construyó una
lista en Python (ej. Caja, que combina cada sesión con su resumen de
movimientos calculado por `cashregister.services`).
"""

from django.utils import timezone


def rango_fechas(request, campo_desde='desde', campo_hasta='hasta', por_defecto_hoy=False):
    """Lee `desde`/`hasta` (o los nombres de campo indicados) de la
    querystring. Si no se envía ninguno de los dos y `por_defecto_hoy`
    es True, ambos se fijan en el día de hoy (uso típico: reportes que
    deben mostrar "hoy" la primera vez que se abren, sin filtros
    todavía aplicados por el usuario).
    """
    desde = request.GET.get(campo_desde, '').strip()
    hasta = request.GET.get(campo_hasta, '').strip()
    if not desde and not hasta and por_defecto_hoy:
        hoy = timezone.localdate().isoformat()
        desde = hasta = hoy
    return desde, hasta


def fecha_unica(request, campo='fecha', por_defecto_hoy=True):
    """Lee una fecha única de la querystring (ej. reporte de Ventas del
    día). Por defecto usa el día de hoy si no se envía ninguna."""
    fecha = request.GET.get(campo, '').strip()
    if not fecha and por_defecto_hoy:
        fecha = timezone.localdate().isoformat()
    return fecha


def ordenar_lista(datos, orden, campos):
    """Ordena una lista de dicts (o de objetos) según `?orden=` de la
    URL, contra un whitelist de campos permitidos.

    - `datos`: lista de dicts o de objetos.
    - `orden`: valor crudo del parámetro `orden` (ej. 'total' o
      '-total'; el prefijo '-' indica descendente).
    - `campos`: dict {nombre_publico: nombre_de_campo_real}. Solo se
      ordena si `orden` (sin el signo) está en este whitelist;
      cualquier otro valor deja la lista sin tocar.

    Los valores None se ordenan siempre al final, sin importar el
    sentido, para que los reportes no muestren "vacíos" mezclados
    entre los datos.
    """
    if not orden or not datos:
        return datos

    descendente = orden.startswith('-')
    clave_publica = orden[1:] if descendente else orden
    campo = campos.get(clave_publica)
    if not campo:
        return datos

    def _valor(item):
        crudo = item.get(campo) if isinstance(item, dict) else getattr(item, campo, None)
        return (crudo is None, crudo)

    return sorted(datos, key=_valor, reverse=descendente)


def aplicar_orden_queryset(queryset, orden, campos, default=None):
    """Igual que `ordenar_lista` pero para QuerySets: aplica
    `.order_by()` directamente en la base de datos (más eficiente que
    traer todo a Python para ordenar), validando `orden` contra el
    mismo tipo de whitelist {nombre_publico: nombre_de_campo_orm}.

    Si `orden` no viene o no está en el whitelist, aplica `default`
    (una lista de campos para `.order_by()`) si se indicó, o deja el
    ordenamiento por defecto del modelo (Meta.ordering).
    """
    if orden:
        descendente = orden.startswith('-')
        clave_publica = orden[1:] if descendente else orden
        campo = campos.get(clave_publica)
        if campo:
            return queryset.order_by(('-' if descendente else '') + campo)
    if default:
        return queryset.order_by(*default)
    return queryset

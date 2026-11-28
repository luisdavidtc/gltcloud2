"""
Template tags del módulo de Reportes.

`query_replace` arma la querystring actual reemplazando (o agregando)
un único parámetro, sin tocar los demás filtros aplicados. Se usa en
los encabezados de columna ordenables: cada encabezado enlaza a
"?...filtros actuales...&orden=campo" sin perder fecha/usuario/método
de pago ya elegidos por el usuario.
"""

from django import template

register = template.Library()


@register.simple_tag(takes_context=True)
def query_replace(context, **kwargs):
    request = context['request']
    query = request.GET.copy()
    for clave, valor in kwargs.items():
        query[clave] = valor
    return query.urlencode()


@register.filter
def negativo(campo):
    """Antepone '-' a un nombre de campo, para armar el enlace de orden
    descendente de una columna (ej. 'total' -> '-total')."""
    return f'-{campo}'

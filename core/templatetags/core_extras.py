"""
Template tags compartidos de `core`.

`query_replace` arma la querystring actual reemplazando (o agregando) un
parámetro sin tocar los demás — se usa en `templates/partials/_pagination.html`
para que "Página siguiente" no pierda los filtros de búsqueda que el
usuario ya aplicó. Reemplaza el patrón anterior de reconstruir la
querystring a mano campo por campo (ej. `?page=N&q={{ busqueda }}&estado={{ estado_filtro }}...`
en `providers/provider_list.html`), que se rompía en silencio cada vez
que se agregaba un filtro nuevo a una pantalla y alguien olvidaba
repetirlo en el enlace de paginación.
"""

from django import template
from django.template.defaultfilters import floatformat
from django.utils.translation import override

register = template.Library()


@register.filter
def importe_cop(valor):
    with override('es-co'):
        return floatformat(valor, '2g')


@register.simple_tag(takes_context=True)
def query_replace(context, **kwargs):
    request = context['request']
    query = request.GET.copy()
    for clave, valor in kwargs.items():
        query[clave] = valor
    return query.urlencode()

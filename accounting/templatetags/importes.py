from django import template
from django.template.defaultfilters import floatformat
from django.utils.translation import override

register = template.Library()


@register.filter
def importe_cop(valor):
    with override('es-co'):
        return floatformat(valor, '-2g')

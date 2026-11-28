from django import template

from security.privilegios import tiene_permiso

register = template.Library()


@register.filter
def puede(request, codigo):
    """{% if request|puede:'ventas.crear' %} ... {% endif %}"""
    return tiene_permiso(request, codigo)


@register.filter
def puede_alguno(request, codigos):
    """{% if request|puede_alguno:'a.ver,b.ver' %} (basta uno)."""
    return any(tiene_permiso(request, c.strip()) for c in codigos.split(','))

from django import template
register = template.Library()


@register.filter
def cantidad_arqueo(form, denominacion):
    if form:
        value = form[f'cantidad_{denominacion}'].value()
        return value if value is not None else 0
    return 0

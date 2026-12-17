from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from django import template

register = template.Library()


@register.filter
def cop(valor):
    """Formato colombiano para mostrar importes como $117.936."""
    try:
        numero = Decimal(str(valor)).quantize(Decimal('1'), rounding=ROUND_HALF_UP)
    except (InvalidOperation, TypeError, ValueError):
        return '$0'
    entero = f'{int(numero):,}'.replace(',', '.')
    return f'${entero}'

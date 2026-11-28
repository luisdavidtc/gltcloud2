from decimal import Decimal, InvalidOperation

from django.core.exceptions import ValidationError
from django.core.validators import DecimalValidator


def cantidad_decimal(valor, unidad='UND'):
    try:
        cantidad = Decimal(str(valor or 0).replace(',', '.'))
        DecimalValidator(12, 3)(cantidad)
    except (InvalidOperation, ValidationError) as exc:
        raise ValueError('Ingresa una cantidad válida con hasta tres decimales.') from exc
    if unidad == 'UND' and cantidad != cantidad.to_integral_value():
        raise ValueError('Los productos en UND requieren una cantidad entera.')
    return cantidad


def cantidad_json(valor):
    return int(valor) if valor == int(valor) else float(valor)

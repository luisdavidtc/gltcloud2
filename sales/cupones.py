"""Validación y redención compartidas entre POS y tienda."""
import re

from django.db import connection
from django.db.models import F, Q
from django.utils import timezone


def normalizar_codigo(valor):
    codigo = (valor or '').strip()
    if codigo and not re.fullmatch(r'[a-zA-Z0-9_-]{1,40}', codigo):
        raise ValueError('El código admite hasta 40 letras, números, guiones y guiones bajos.')
    return codigo.upper()


def buscar_cupon(empresa, valor, *, redimir=False):
    from .models import CuponDescuento

    codigo = normalizar_codigo(valor)
    if not codigo:
        return None
    if redimir and not connection.in_atomic_block:
        raise RuntimeError('La redención requiere una transacción de venta o pedido.')

    disponibles = CuponDescuento.objects.filter(empresa=empresa, codigo=codigo, activo=True).filter(
        Q(vence_en__isnull=True) | Q(vence_en__gt=timezone.now()),
        Q(max_usos__isnull=True) | Q(usos__lt=F('max_usos')),
    )
    if redimir:
        # Un UPDATE condicional protege el cupo incluso en SQLite.
        if disponibles.update(usos=F('usos') + 1):
            return CuponDescuento.objects.get(empresa=empresa, codigo=codigo)
    else:
        cupon = disponibles.first()
        if cupon is not None:
            return cupon
    raise ValueError('El cupón no está disponible o agotó sus usos.')

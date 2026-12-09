"""Validación y redención compartidas entre POS y tienda."""
import re
from decimal import Decimal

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
        Q(inicia_en__isnull=True) | Q(inicia_en__lte=timezone.now()),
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


def aplicar_cupon(empresa, codigo, lineas, documento='', *, redimir=False):
    """Evalúa importes brutos (IVA incluido) de pares producto/subtotal."""
    from .models import Sale
    from tienda.models import PedidoOnline

    cupon = buscar_cupon(empresa, codigo, redimir=redimir)
    if cupon is None:
        return None, Decimal('0'), [], ''
    documento = re.sub(r'[^A-Z0-9]', '', (documento or '').upper())[:30]
    if documento == 'CF000000':
        documento = ''
    if cupon.max_usos_cliente is not None:
        if not documento:
            raise ValueError('Indica el documento del cliente para aplicar este cupón.')
        filtros = {'empresa': empresa, 'cupon_codigo': cupon.codigo, 'cupon_documento': documento}
        usos = (
            Sale.objects.filter(**filtros, pedido_online__isnull=True).count()
            + PedidoOnline.objects.filter(**filtros).count()
        )
        if usos >= cupon.max_usos_cliente:
            raise ValueError('Este documento ya agotó sus usos del cupón.')

    total = sum((importe for _, importe in lineas), Decimal('0'))
    if total < cupon.compra_minima:
        raise ValueError('El carrito no alcanza la compra mínima del cupón.')
    elegibles = [
        (producto, importe) for producto, importe in lineas
        if (not cupon.producto_id or producto.pk == cupon.producto_id)
        and (not cupon.categoria_id or producto.categoria_id == cupon.categoria_id)
    ]
    base = sum((importe for _, importe in elegibles), Decimal('0'))
    descuento = min(base, cupon.valor_fijo or base * cupon.porcentaje / 100)
    if cupon.descuento_maximo is not None:
        descuento = min(descuento, cupon.descuento_maximo)
    descuento = descuento.quantize(Decimal('0.01'))
    if descuento <= 0:
        raise ValueError('El pedido no tiene productos que puedan recibir este descuento.')
    if descuento >= total:
        raise ValueError('El total después del cupón debe ser mayor que cero.')
    return cupon, descuento, sorted({producto.pk for producto, _ in elegibles}), documento

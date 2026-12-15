"""Consumo de ingredientes en la transacción de venta del POS."""

from collections import defaultdict
from decimal import Decimal, ROUND_HALF_UP

from django.db import transaction

from inventory.models import MovimientoInventario, ProductoEmpresa
from inventory.services import registrar_movimiento_pe

from .models import VersionReceta

PASO_STOCK = Decimal('0.001')


def movimientos_receta(venta):
    return MovimientoInventario.objects.filter(
        empresa_id=venta.empresa_id, clave__startswith=f'receta-venta:{venta.pk}:',
    )


@transaction.atomic
def consumir_receta(item, producto_empresa, usuario):
    receta = VersionReceta.objects.filter(producto_empresa=producto_empresa).first()
    if receta is None:
        return
    cantidades = defaultdict(Decimal)
    for linea in receta.ingredientes:
        cantidades[linea['producto_empresa_id']] += Decimal(linea.get('cantidad_bruta', linea['cantidad_inventario']))
    ingredientes = ProductoEmpresa.objects.select_for_update(of=('self',)).filter(
        empresa_id=producto_empresa.empresa_id, pk__in=cantidades, activo=True,
    ).select_related('empresa', 'producto').order_by('pk')
    ingredientes = list(ingredientes)
    if len(ingredientes) != len(cantidades):
        raise ValueError('La receta tiene insumos sin disponibilidad en este local.')
    for insumo in ingredientes:
        if not insumo.producto.inventariable:
            continue
        unidades = (cantidades[insumo.pk] * item.cantidad / receta.porciones).quantize(
            PASO_STOCK, rounding=ROUND_HALF_UP,
        )
        if not unidades:
            continue
        if insumo.stock < unidades:
            raise ValueError(f'Stock insuficiente de {insumo.producto.nombre}: se requieren {unidades}.')
        insumo.stock -= unidades
        insumo.save(update_fields=['stock'])
        registrar_movimiento_pe(
            insumo, -unidades, 'venta', usuario=usuario, documento=item.venta.numero,
            detalle=f'Insumo de {producto_empresa.producto.nombre} · receta v{receta.numero}',
            clave=f'receta-venta:{item.venta_id}:{item.pk}:{insumo.pk}',
        )


@transaction.atomic
def revertir_recetas(venta, usuario):
    movimientos = list(movimientos_receta(venta).select_related('bodega').order_by('producto_id', 'pk'))
    if not movimientos:
        return
    productos = {
        pe.producto_id: pe for pe in ProductoEmpresa.objects.select_for_update(of=('self',))
        .filter(empresa_id=venta.empresa_id, producto_id__in={mov.producto_id for mov in movimientos})
        .select_related('empresa', 'producto').order_by('pk')
    }
    for movimiento in movimientos:
        pe = productos[movimiento.producto_id]
        delta = -movimiento.cantidad
        pe.stock += delta
        pe.save(update_fields=['stock'])
        registrar_movimiento_pe(
            pe, delta, 'anulacion_venta', usuario=usuario, documento=venta.numero,
            costo=movimiento.costo_unitario, detalle='Reintegro de insumo por anulación de venta',
            clave=f'anulacion-receta:{movimiento.pk}',
            bodega=movimiento.bodega if movimiento.bodega and movimiento.bodega.activa else None,
        )

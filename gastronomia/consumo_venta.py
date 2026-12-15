"""Consumo por receta dentro de la transacción de ventas, y reversas por documento."""
from collections import defaultdict
from decimal import Decimal, ROUND_HALF_UP

from django.db import transaction

from inventory.bodegas import principal_de
from inventory.models import ExistenciaBodega, MovimientoInventario, ProductoEmpresa, UnidadMedida
from inventory.services import registrar_movimiento_pe

from .models import ConfiguracionConsumo, ConsumoRecetaPOS, PoliticaStockReceta
from .recetas import ultimas_versiones

PASO_STOCK = Decimal('0.001')
CENTAVO = Decimal('0.01')
ORIGEN = MovimientoInventario.Origen


class ConfirmarFaltantes(ValueError):
    pass


def movimientos_receta(venta):
    return MovimientoInventario.objects.filter(
        empresa_id=venta.empresa_id, clave__startswith=f'receta-venta:{venta.pk}:',
    )


def resolver_receta(producto_empresa, cantidad):
    empresa = producto_empresa.empresa
    vigentes = {version.producto_empresa_id: version for version in ultimas_versiones(empresa)}
    version = vigentes.get(producto_empresa.pk)
    if version is None:
        raise ValueError('El producto requiere una versión de receta vigente.')
    aplicadas, cache = {}, {}
    productos = {
        pe.pk: pe for pe in ProductoEmpresa.objects.filter(
            empresa=empresa, activo=True, pk__in={
                linea['producto_empresa_id'] for ficha in vigentes.values() for linea in ficha.ingredientes
            },
        ).select_related('producto')
    }

    def expandir(ficha, ancestros):
        if ficha.pk in ancestros or len(ancestros) >= 100:
            raise ValueError('La receta contiene un ciclo o supera el máximo de 100 niveles.')
        if ficha.pk in cache:
            return cache[ficha.pk]
        aplicadas[str(ficha.producto_empresa_id)] = ficha.pk
        requisitos = defaultdict(Decimal)
        for linea in ficha.ingredientes:
            clave = linea['producto_empresa_id']
            pe = productos.get(clave)
            if pe is None:
                raise ValueError(f'El ingrediente {linea["nombre"]} no está activo en este local.')
            if pe.producto.unidad_medida != linea['unidad_inventario']:
                raise ValueError(f'La unidad de {pe.producto.nombre} cambió. Publica una nueva versión de la receta.')
            unidades = Decimal(linea.get('cantidad_bruta', linea['cantidad_inventario']))
            subreceta = vigentes.get(clave)
            if subreceta:
                rendimiento = subreceta.rendimiento_neto if pe.producto.unidad_medida != UnidadMedida.UND else subreceta.porciones
                if not rendimiento:
                    raise ValueError(f'Define el rendimiento neto de la subreceta {pe.producto.nombre}.')
                for real, cantidad_base in expandir(subreceta, ancestros | {ficha.pk}).items():
                    requisitos[real] += cantidad_base * unidades / rendimiento
            elif pe.producto.inventariable:
                requisitos[clave] += unidades
            else:
                raise ValueError(f'{pe.producto.nombre} necesita una subreceta o control de inventario.')
        cache[ficha.pk] = requisitos
        return requisitos

    factor = cantidad / version.porciones
    requisitos = expandir(version, frozenset())
    return version, aplicadas, {
        clave: cantidad for clave, unidades in requisitos.items()
        if (cantidad := (unidades * factor).quantize(PASO_STOCK, rounding=ROUND_HALF_UP)) > 0
    }


def stock_bodega(pe, bodega, principal):
    if bodega is None:
        return pe.stock
    filas = list(ExistenciaBodega.objects.filter(empresa=pe.empresa, producto=pe.producto))
    stock = sum(fila.stock for fila in filas if fila.bodega_id == bodega.pk)
    if principal and bodega.pk == principal.pk:
        stock += pe.stock - sum(fila.stock for fila in filas)
    return stock


@transaction.atomic
def consumir_receta(item, producto_empresa, usuario, confirmado=False):
    if ConsumoRecetaPOS.objects.filter(item=item).exists():
        return []
    version, versiones, requisitos = resolver_receta(producto_empresa, item.cantidad)
    empresa = producto_empresa.empresa
    config = ConfiguracionConsumo.objects.filter(empresa=empresa).select_related('bodega').first()
    politica = config.politica if config else PoliticaStockReceta.ALERTA
    principal = principal_de(empresa)
    bodega = (config.bodega if config else None) or principal
    if not bodega.activa or bodega.empresa_id != empresa.pk:
        raise ValueError('La bodega de consumo del restaurante debe estar activa y pertenecer al local.')
    ingredientes = list(ProductoEmpresa.objects.select_for_update(of=('self',)).filter(
        empresa=empresa, pk__in=requisitos, activo=True,
    ).select_related('empresa', 'producto').order_by('pk'))
    if len(ingredientes) != len(requisitos):
        raise ValueError('La receta tiene ingredientes sin disponibilidad en este local.')
    faltantes, alertas = [], []
    for insumo in ingredientes:
        requiere = requisitos[insumo.pk]
        hay = stock_bodega(insumo, bodega, principal)
        nombre = insumo.producto.nombre
        unidad = insumo.producto.get_unidad_medida_display()
        if hay < requiere:
            faltantes.append(f'Falta {nombre}: necesitas {requiere} {unidad}, hay {hay} {unidad}.')
        if hay - requiere < insumo.stock_minimo and insumo.stock_minimo > 0:
            alertas.append(f'{nombre} quedará por debajo del mínimo de inventario.')
    if faltantes and politica == PoliticaStockReceta.BLOQUEAR:
        raise ValueError(' '.join(faltantes))
    if faltantes and politica == PoliticaStockReceta.CONFIRMAR and not confirmado:
        raise ConfirmarFaltantes(' '.join(faltantes))

    costo = Decimal(0)
    for insumo in ingredientes:
        unidades = requisitos[insumo.pk]
        unitario = insumo.costo_promedio or insumo.precio_compra
        costo += unidades * unitario
        insumo.stock -= unidades
        insumo.save(update_fields=['stock'])
        registrar_movimiento_pe(
            insumo, -unidades, ORIGEN.CONSUMO_RECETA, costo=unitario, usuario=usuario,
            documento=item.venta.numero, detalle=f'{item.producto.nombre} · receta v{version.numero}',
            clave=f'receta-venta:{item.venta_id}:{item.pk}:{insumo.pk}', bodega=bodega, estricta=True,
            permitir_negativo=politica != PoliticaStockReceta.BLOQUEAR,
        )
    ConsumoRecetaPOS.objects.create(item=item, version=version, versiones=versiones)
    # El precio de costo se congela en la línea sin alterar su precio de venta.
    item.precio_compra = (costo / item.cantidad).quantize(CENTAVO, rounding=ROUND_HALF_UP)
    type(item).objects.filter(pk=item.pk).update(precio_compra=item.precio_compra)
    return faltantes + alertas


def _revertir(venta, movimientos, usuario, documento, clave, proporcion=Decimal(1), anterior=Decimal(0)):
    movimientos = list(movimientos.select_related('bodega').order_by('producto_id', 'pk'))
    productos = {
        pe.producto_id: pe for pe in ProductoEmpresa.objects.select_for_update(of=('self',))
        .filter(empresa_id=venta.empresa_id, producto_id__in={mov.producto_id for mov in movimientos})
        .select_related('empresa', 'producto').order_by('pk')
    }
    for movimiento in movimientos:
        pe = productos[movimiento.producto_id]
        delta = (-movimiento.cantidad * proporcion).quantize(PASO_STOCK, rounding=ROUND_HALF_UP)
        delta -= (-movimiento.cantidad * anterior).quantize(PASO_STOCK, rounding=ROUND_HALF_UP)
        if delta <= 0 or MovimientoInventario.objects.filter(clave=f'{clave}:{movimiento.pk}').exists():
            continue
        pe.stock += delta
        pe.save(update_fields=['stock'])
        registrar_movimiento_pe(
            pe, delta, ORIGEN.REVERSA_RECETA, usuario=usuario, documento=documento,
            costo=movimiento.costo_unitario, detalle=f'Reintegro autorizado · venta {venta.numero}',
            clave=f'{clave}:{movimiento.pk}',
            bodega=movimiento.bodega if movimiento.bodega and movimiento.bodega.activa else None,
        )


@transaction.atomic
def revertir_recetas(venta, usuario):
    _revertir(venta, movimientos_receta(venta), usuario, venta.numero, 'anulacion-receta')


@transaction.atomic
def reintegrar_receta_nota(nota, item, cantidad, usuario):
    consumo = ConsumoRecetaPOS.objects.select_for_update().filter(item=item).first()
    if consumo is None:
        return
    venta = nota.venta
    clave = f'nc-receta:{nota.pk}:{item.pk}'
    if MovimientoInventario.objects.filter(empresa=venta.empresa, clave__startswith=f'{clave}:').exists():
        return
    nueva_cantidad = consumo.reintegrado + cantidad
    if nueva_cantidad > item.cantidad:
        raise ValueError('El reintegro de la receta excede la cantidad vendida.')
    movimientos = movimientos_receta(venta).filter(
        clave__startswith=f'receta-venta:{venta.pk}:{item.pk}:', origen=ORIGEN.CONSUMO_RECETA,
    )
    _revertir(venta, movimientos, usuario, nota.numero, clave,
              nueva_cantidad / item.cantidad, consumo.reintegrado / item.cantidad)
    consumo.reintegrado = nueva_cantidad
    consumo.save(update_fields=['reintegrado'])

"""
Lógica de negocio de Órdenes de compra y Recepción de mercancía.

Reglas centrales (todas dentro de `transaction.atomic()`):

* Crear, editar, enviar a aprobación o aprobar una orden NUNCA toca inventario.
* El stock y el Kardex solo se mueven en `confirmar_recepcion`, una vez por
  recepción: la recepción se bloquea y se marca CONFIRMADA en la misma
  transacción, y cada movimiento de Kardex lleva una `clave` única
  (`recepcion:<id>:<item>`) que la base de datos no deja repetir.
* Solo entra al inventario lo ACEPTADO (recibido − dañado − devuelto) y nunca
  más de lo pendiente en la orden.
* La factura de compra (`generar_factura`) reutiliza `confirmar_compra`
  (Caja, Tesorería o Cuenta por pagar) pero NO vuelve a sumar stock: ver la
  marca `recepcion_origen` en `purchases.services.confirmar_compra`.

Los errores de negocio se lanzan como `ValueError`; la vista los muestra y la
transacción se revierte completa.
"""

from decimal import Decimal

from django.db import transaction
from django.db.models import F
from django.utils import timezone

from inventory import services as inventory_services

from . import services as compras_services
from .models import (
    Compra, ConsecutivoCompras, EventoCompra, ItemCompra, ItemOrdenCompra, ItemRecepcion,
    OrdenCompra, RecepcionMercancia,
)

CERO = Decimal('0')


def registrar_evento(orden, usuario, accion, detalle='', recepcion=None):
    return EventoCompra.objects.create(
        orden=orden, recepcion=recepcion, usuario=usuario, accion=accion, detalle=(detalle or '')[:255],
    )


# ---------------------------------------------------------------- órdenes

def _validar_lineas_orden(lineas):
    if not lineas:
        raise ValueError('Debes agregar al menos un producto a la orden.')
    for ln in lineas:
        nombre = ln['producto'].nombre
        if ln['cantidad'] <= 0:
            raise ValueError(f'La cantidad de "{nombre}" debe ser mayor que cero.')
        if ln['costo'] < 0:
            raise ValueError(f'El costo de "{nombre}" no puede ser negativo.')
        if ln['descuento'] < 0:
            raise ValueError(f'El descuento de "{nombre}" no puede ser negativo.')
        if ln['descuento'] > ln['costo'] * ln['cantidad']:
            raise ValueError(f'El descuento de "{nombre}" supera el valor de la línea.')


def guardar_orden(orden, lineas, usuario):
    """Crea o actualiza una orden (en BORRADOR o PENDIENTE) con sus líneas y
    recalcula los totales. `orden` llega con los datos de cabecera ya
    asignados (empresa, proveedor, bodega, forma_pago, descuento_porcentaje,
    iva_porcentaje, fecha_esperada, observaciones). Reemplaza las líneas
    anteriores. Nunca toca inventario."""
    _validar_lineas_orden(lineas)
    with transaction.atomic():
        nueva = orden.pk is None
        if nueva:
            orden.numero = ConsecutivoCompras.siguiente(orden.empresa, ConsecutivoCompras.Tipo.ORDEN)
            orden.creado_por = usuario
            orden.estado = OrdenCompra.Estado.BORRADOR
            orden.save()
        else:
            bloqueada = OrdenCompra.objects.select_for_update().get(pk=orden.pk)
            if not bloqueada.es_editable:
                raise ValueError('Solo se puede editar una orden en borrador o pendiente de aprobación.')
            orden.save()
            orden.items.all().delete()
        for ln in lineas:
            ItemOrdenCompra.objects.create(
                orden=orden, producto=ln['producto'], cantidad=ln['cantidad'],
                costo_unitario=ln['costo'], descuento=ln['descuento'],
            )
        orden.recalcular()
        registrar_evento(orden, usuario, 'creada' if nueva else 'editada', f'Total ${orden.total:,.0f}')
    return orden


def _orden_bloqueada(orden):
    return OrdenCompra.objects.select_for_update().get(pk=orden.pk)


def enviar_a_aprobacion(orden, usuario):
    with transaction.atomic():
        o = _orden_bloqueada(orden)
        if o.estado != OrdenCompra.Estado.BORRADOR:
            raise ValueError('Solo una orden en borrador se puede enviar a aprobación.')
        if not o.items.exists():
            raise ValueError('La orden no tiene productos.')
        o.estado = OrdenCompra.Estado.PENDIENTE
        o.save(update_fields=['estado'])
        registrar_evento(o, usuario, 'enviada a aprobación')
    orden.estado = o.estado
    return orden


def aprobar_orden(orden, usuario):
    """PENDIENTE → APROBADA. No mueve inventario."""
    with transaction.atomic():
        o = _orden_bloqueada(orden)
        if o.estado != OrdenCompra.Estado.PENDIENTE:
            raise ValueError('Solo una orden pendiente de aprobación se puede aprobar.')
        o.estado = OrdenCompra.Estado.APROBADA
        o.aprobado_por = usuario
        o.fecha_aprobacion = timezone.now()
        o.save(update_fields=['estado', 'aprobado_por', 'fecha_aprobacion'])
        registrar_evento(o, usuario, 'aprobada')
    orden.estado = o.estado
    return orden


def cancelar_orden(orden, usuario, motivo=''):
    """Cancela una orden sin recepciones confirmadas. Las recepciones en
    borrador se anulan; no hay nada que revertir en inventario."""
    motivo = (motivo or '').strip()
    if not motivo:
        raise ValueError('Indica el motivo de la cancelación.')
    with transaction.atomic():
        o = _orden_bloqueada(orden)
        if not o.puede_cancelarse:
            raise ValueError(
                'No se puede cancelar: la orden ya tiene mercancía recibida o ya está cerrada.'
                if o.estado in (OrdenCompra.Estado.PARCIAL, OrdenCompra.Estado.RECIBIDA)
                else 'Esta orden ya está cancelada.'
            )
        if o.recepciones.filter(estado=RecepcionMercancia.Estado.CONFIRMADA).exists():
            raise ValueError('No se puede cancelar una orden con recepciones confirmadas.')
        o.recepciones.filter(estado=RecepcionMercancia.Estado.BORRADOR).update(
            estado=RecepcionMercancia.Estado.ANULADA)
        o.estado = OrdenCompra.Estado.CANCELADA
        o.cancelado_por = usuario
        o.fecha_cancelacion = timezone.now()
        o.motivo_cancelacion = motivo[:255]
        o.save(update_fields=['estado', 'cancelado_por', 'fecha_cancelacion', 'motivo_cancelacion'])
        registrar_evento(o, usuario, 'cancelada', motivo)
    orden.estado = o.estado
    return orden


# ------------------------------------------------------------ recepciones

def _validar_lineas_recepcion(lineas):
    vistos = set()
    hay_recibido = False
    for ln in lineas:
        item = ln['item_orden']
        nombre = item.producto.nombre
        if item.pk in vistos:
            raise ValueError(f'"{nombre}" aparece dos veces en la recepción.')
        vistos.add(item.pk)
        recibida, danada, devuelta = ln['recibida'], ln['danada'], ln['devuelta']
        if min(recibida, danada, devuelta, ln['faltante']) < 0:
            raise ValueError(f'Las cantidades de "{nombre}" no pueden ser negativas.')
        if danada + devuelta > recibida:
            raise ValueError(f'En "{nombre}", lo dañado y lo devuelto no puede superar lo recibido.')
        if ln['costo'] < 0:
            raise ValueError(f'El costo de "{nombre}" no puede ser negativo.')
        aceptada = recibida - danada - devuelta
        if aceptada > item.pendiente:
            raise ValueError(
                f'"{nombre}": se aceptan {aceptada} unidades pero la orden solo tiene {item.pendiente} pendientes.'
            )
        hay_recibido = hay_recibido or recibida > 0
    if not hay_recibido:
        raise ValueError('Registra la cantidad recibida de al menos un producto.')


def guardar_recepcion(recepcion, lineas, usuario):
    """Crea o actualiza una recepción en BORRADOR. `lineas`: dicts con
    `item_orden`, `recibida`, `danada`, `devuelta`, `faltante`, `costo`,
    `precio_venta` (o None) y `observacion`. No toca inventario."""
    _validar_lineas_recepcion(lineas)
    with transaction.atomic():
        orden = _orden_bloqueada(recepcion.orden)
        if not orden.puede_recibir:
            raise ValueError('La orden debe estar aprobada (o parcialmente recibida) para recibir mercancía.')
        nueva = recepcion.pk is None
        if nueva:
            recepcion.numero = ConsecutivoCompras.siguiente(recepcion.empresa, ConsecutivoCompras.Tipo.RECEPCION)
            recepcion.creado_por = usuario
            recepcion.estado = RecepcionMercancia.Estado.BORRADOR
            recepcion.proveedor = orden.proveedor
            recepcion.save()
        else:
            actual = RecepcionMercancia.objects.select_for_update().get(pk=recepcion.pk)
            if actual.estado != RecepcionMercancia.Estado.BORRADOR:
                raise ValueError('Solo se puede editar una recepción en borrador.')
            recepcion.save()
            recepcion.items.all().delete()
        for ln in lineas:
            if ln['item_orden'].orden_id != orden.pk:
                raise ValueError('Una línea no pertenece a la orden de compra.')
            ItemRecepcion.objects.create(
                recepcion=recepcion, item_orden=ln['item_orden'], producto=ln['item_orden'].producto,
                cantidad_recibida=ln['recibida'], cantidad_danada=ln['danada'],
                cantidad_devuelta=ln['devuelta'], cantidad_faltante=ln['faltante'],
                costo_unitario=ln['costo'], precio_venta=ln.get('precio_venta'),
                observacion=(ln.get('observacion') or '')[:200],
            )
        registrar_evento(
            orden, usuario, 'recepción registrada' if nueva else 'recepción editada',
            recepcion.numero, recepcion=recepcion,
        )
    return recepcion


def anular_recepcion_borrador(recepcion, usuario):
    with transaction.atomic():
        r = RecepcionMercancia.objects.select_for_update().get(pk=recepcion.pk)
        if r.estado != RecepcionMercancia.Estado.BORRADOR:
            raise ValueError('Solo se puede anular una recepción en borrador (una confirmada ya movió inventario).')
        r.estado = RecepcionMercancia.Estado.ANULADA
        r.save(update_fields=['estado'])
        registrar_evento(r.orden, usuario, 'recepción anulada', r.numero, recepcion=r)
    recepcion.estado = r.estado
    return recepcion


def confirmar_recepcion(recepcion, usuario):
    """Confirma una recepción en BORRADOR: suma al inventario (por empresa y
    bodega) y registra el Kardex SOLO lo aceptado, actualiza lo recibido de
    la orden y su estado (parcialmente recibida / recibida).

    Idempotente ante doble clic o doble pestaña: la fila de la recepción se
    bloquea, el estado se revalida bajo el bloqueo y cada movimiento de
    Kardex usa una clave única."""
    with transaction.atomic():
        r = RecepcionMercancia.objects.select_for_update().select_related('empresa').get(pk=recepcion.pk)
        if r.estado != RecepcionMercancia.Estado.BORRADOR:
            raise ValueError('Esta recepción ya fue confirmada o anulada.')
        orden = _orden_bloqueada(r.orden)
        if not orden.puede_recibir:
            raise ValueError('La orden ya no admite recepciones (estado: %s).' % orden.get_estado_display())
        items = list(r.items.select_related('producto', 'item_orden'))
        if not items or not any(i.cantidad_recibida > 0 for i in items):
            raise ValueError('La recepción no tiene mercancía recibida.')
        bodega = r.bodega or orden.bodega

        for it in items:
            io = ItemOrdenCompra.objects.select_for_update().get(pk=it.item_orden_id)
            aceptada = it.cantidad_aceptada
            if aceptada > io.pendiente:
                raise ValueError(
                    f'"{it.producto.nombre}": se aceptan {aceptada} unidades pero la orden solo tiene '
                    f'{io.pendiente} pendientes.'
                )
            if aceptada <= 0:
                continue
            if it.producto.inventariable:
                pe = inventory_services.registrar_entrada_inventario(it.producto, r.empresa, aceptada, it.costo_unitario)
                if it.precio_venta is not None and it.precio_venta > 0:
                    pe.precio_venta = it.precio_venta
                    pe.save(update_fields=['precio_venta'])
                inventory_services.registrar_movimiento_pe(
                    pe, aceptada, 'compra', usuario=usuario, costo=it.costo_unitario,
                    documento=r.numero, detalle=f'Recepción de mercancía · {orden.numero}',
                    clave=f'recepcion:{r.pk}:{it.pk}', bodega=bodega, estricta=True,
                )
            ItemOrdenCompra.objects.filter(pk=io.pk).update(cantidad_recibida=F('cantidad_recibida') + aceptada)

        pendientes = [i for i in orden.items.all() if i.pendiente > 0]
        if not pendientes:
            orden.estado = OrdenCompra.Estado.RECIBIDA
        elif any(i.cantidad_recibida > 0 for i in orden.items.all()):
            orden.estado = OrdenCompra.Estado.PARCIAL
        orden.save(update_fields=['estado'])

        r.estado = RecepcionMercancia.Estado.CONFIRMADA
        r.confirmado_por = usuario
        r.fecha_confirmacion = timezone.now()
        r.save(update_fields=['estado', 'confirmado_por', 'fecha_confirmacion'])
        registrar_evento(
            orden, usuario, 'recepción confirmada',
            f'{r.numero}: {sum(i.cantidad_aceptada for i in items)} u. al inventario', recepcion=r,
        )
    recepcion.estado = r.estado
    return r


# ---------------------------------------------------------------- factura

def generar_factura(recepcion, usuario, *, forma_pago, metodo_pago=None, numero_factura_proveedor='',
                    sesion_caja=None):
    """Genera y confirma la factura de compra (`Compra`) de una recepción
    confirmada: contado → Caja o Tesorería; crédito → Cuenta por pagar con el
    plazo del proveedor. No suma stock (ya entró al confirmar la recepción).
    Una recepción solo se factura una vez."""
    with transaction.atomic():
        r = RecepcionMercancia.objects.select_for_update().select_related('orden', 'proveedor').get(pk=recepcion.pk)
        if r.estado != RecepcionMercancia.Estado.CONFIRMADA:
            raise ValueError('Solo se puede facturar una recepción confirmada.')
        if r.compra_id is not None:
            raise ValueError('Esta recepción ya tiene una factura de compra.')
        items = [i for i in r.items.select_related('item_orden', 'producto') if i.cantidad_aceptada > 0]
        if not items:
            raise ValueError('No hay mercancía aceptada para facturar.')
        orden = r.orden
        if forma_pago not in Compra.FormaPago.values:
            raise ValueError('Forma de pago inválida.')

        compra = Compra.objects.create(
            empresa=r.empresa, proveedor=r.proveedor, creado_por=usuario, forma_pago=forma_pago,
            metodo_pago=metodo_pago if forma_pago == Compra.FormaPago.CONTADO else None,
            bodega=r.bodega or orden.bodega,
            numero_factura_proveedor=(numero_factura_proveedor or r.numero_factura_proveedor)[:50],
            descuento_porcentaje=orden.descuento_porcentaje, iva_porcentaje=orden.iva_porcentaje,
            observaciones=f'Generada desde {r.numero} · {orden.numero}',
        )
        for it in items:
            io = it.item_orden
            bruto = it.costo_unitario * it.cantidad_aceptada
            desc = (io.descuento * it.cantidad_aceptada / io.cantidad).quantize(Decimal('0.01')) if io.cantidad else CERO
            ItemCompra.objects.create(
                compra=compra, producto=it.producto, cantidad=it.cantidad_aceptada,
                costo_unitario=it.costo_unitario, descuento=min(desc, bruto),
            )
        compra.recalcular()
        r.compra = compra
        r.save(update_fields=['compra'])
        # `confirmar_compra` detecta `recepcion_origen` y no vuelve a mover stock.
        compras_services.confirmar_compra(compra, sesion_caja=sesion_caja, usuario=usuario)
        registrar_evento(
            orden, usuario, 'factura de compra generada',
            f'{compra.numero} ({compra.get_forma_pago_display()}) ${compra.total:,.0f}', recepcion=r,
        )
    return compra

"""
Servicios de Órdenes de compra y Recepción de mercancía.

Reglas centrales:
- Crear, editar, enviar, aprobar o cancelar una orden NUNCA toca inventario.
- El stock entra SOLO en `confirmar_recepcion`, vía los servicios existentes
  de `inventory` (registrar_entrada_inventario + registrar_movimiento_pe con
  clave idempotente `oc-rec:<recepcion>:<item>`), dentro de
  `transaction.atomic()` y con `select_for_update` sobre la recepción y la
  orden (protege contra doble clic / doble confirmación).
- La factura del proveedor se registra como una `Compra` normal vinculada a
  la orden y se confirma con `confirmar_compra(..., omitir_inventario=True)`:
  reutiliza Caja / Tesorería / Cuentas por pagar sin volver a meter stock.
"""

from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from inventory import services as inventory_services

from .models import (
    Compra, ConsecutivoDocumento, HistorialOrdenCompra, ItemCompra, ItemOrdenCompra,
    ItemRecepcion, OrdenCompra, RecepcionOrden,
)
from .services import confirmar_compra

E = OrdenCompra.Estado


def siguiente_consecutivo(empresa, tipo):
    """Devuelve 'OC-00001', 'REC-00001'... único por empresa (seguro ante
    concurrencia: bloquea la fila del contador)."""
    with transaction.atomic():
        ConsecutivoDocumento.objects.get_or_create(empresa=empresa, tipo=tipo)
        cons = ConsecutivoDocumento.objects.select_for_update().get(empresa=empresa, tipo=tipo)
        modelo = OrdenCompra if tipo == 'OC' else RecepcionOrden
        # Por si existieran documentos con números mayores (p. ej. cargados a mano).
        while True:
            cons.ultimo += 1
            numero = f'{tipo}-{cons.ultimo:05d}'
            if not modelo.objects.filter(empresa=empresa, numero=numero).exists():
                break
        cons.save(update_fields=['ultimo'])
        return numero


def registrar_historial(orden, usuario, accion, estado_anterior='', detalle=''):
    return HistorialOrdenCompra.objects.create(
        orden=orden, usuario=usuario if getattr(usuario, 'pk', None) else None, accion=accion,
        estado_anterior=estado_anterior, estado_nuevo=orden.estado, detalle=detalle,
    )


def _bloquear_orden(orden):
    return OrdenCompra.objects.select_for_update().get(pk=orden.pk)


def guardar_orden(orden, lineas, usuario):
    """Crea o actualiza una orden (solo en borrador/pendiente).

    `lineas`: lista de dicts {producto, cantidad, costo_unitario, descuento}.
    Reemplaza los ítems y recalcula totales en servidor. No toca inventario.
    """
    lineas = [ln for ln in lineas if ln['cantidad'] > 0]
    if not lineas:
        raise ValueError('La orden debe tener al menos un producto con cantidad mayor que cero.')
    for ln in lineas:
        if ln['costo_unitario'] < 0 or ln.get('descuento', 0) < 0:
            raise ValueError('Costos y descuentos no pueden ser negativos.')
        if ln.get('descuento', 0) > ln['costo_unitario'] * ln['cantidad']:
            raise ValueError(f'El descuento de "{ln["producto"].nombre}" supera el valor de la línea.')
    if orden.descuento_porcentaje < 0 or orden.descuento_porcentaje > 100:
        raise ValueError('El descuento global debe estar entre 0 y 100 %.')
    if orden.iva_porcentaje < 0 or orden.iva_porcentaje > 100:
        raise ValueError('El IVA debe estar entre 0 y 100 %.')
    with transaction.atomic():
        nueva = orden.pk is None
        if nueva:
            orden.numero = siguiente_consecutivo(orden.empresa, 'OC')
            orden.creado_por = usuario
            orden.estado = E.BORRADOR
        else:
            actual = _bloquear_orden(orden)
            if not actual.es_editable:
                raise ValueError('Solo se pueden editar órdenes en borrador o pendientes de aprobación.')
            orden.estado = actual.estado
        orden.save()
        if not nueva:
            orden.items.all().delete()
        for ln in lineas:
            ItemOrdenCompra.objects.create(
                orden=orden, producto=ln['producto'], cantidad=ln['cantidad'],
                costo_unitario=ln['costo_unitario'], descuento=ln.get('descuento') or Decimal('0'),
            )
        orden.recalcular()
        registrar_historial(orden, usuario, 'Creada' if nueva else 'Editada',
                            detalle=f'Total {orden.total}')
    return orden


def _transicion(orden, usuario, permitidos, nuevo, accion, detalle=''):
    with transaction.atomic():
        actual = _bloquear_orden(orden)
        if actual.estado not in permitidos:
            raise ValueError(
                f'No se puede {accion.lower()} una orden en estado "{actual.get_estado_display()}".')
        anterior = actual.estado
        actual.estado = nuevo
        campos = ['estado']
        if nuevo == E.APROBADA:
            actual.aprobado_por = usuario
            actual.fecha_aprobacion = timezone.now()
            campos += ['aprobado_por', 'fecha_aprobacion']
        actual.save(update_fields=campos)
        registrar_historial(actual, usuario, accion, anterior, detalle)
    orden.refresh_from_db()
    return orden


def enviar_orden(orden, usuario):
    return _transicion(orden, usuario, (E.BORRADOR,), E.PENDIENTE, 'Enviada a aprobación')


def aprobar_orden(orden, usuario, *, autorizado):
    """`autorizado` lo calcula la vista con el privilegio compras.ordenes_aprobar."""
    if not autorizado:
        raise ValueError('No tienes permiso para aprobar órdenes de compra.')
    if not orden.items.exists():
        raise ValueError('La orden no tiene productos.')
    return _transicion(orden, usuario, (E.BORRADOR, E.PENDIENTE), E.APROBADA, 'Aprobada')


def cancelar_orden(orden, usuario, motivo=''):
    """Solo si no tiene recepciones confirmadas (el stock ya entró)."""
    if orden.recepciones.filter(estado=RecepcionOrden.Estado.CONFIRMADA).exists():
        raise ValueError('No se puede cancelar: la orden ya tiene recepciones confirmadas.')
    return _transicion(orden, usuario, (E.BORRADOR, E.PENDIENTE, E.APROBADA), E.CANCELADA,
                       'Cancelada', motivo)


def crear_recepcion(orden, cantidades, usuario, *, bodega=None, numero_remision='', observaciones=''):
    """Crea una recepción en BORRADOR. `cantidades`: {item_orden_id: cantidad}.
    No mueve inventario (eso ocurre en `confirmar_recepcion`)."""
    with transaction.atomic():
        orden_b = _bloquear_orden(orden)
        if not orden_b.es_recibible:
            raise ValueError('Solo se puede recibir mercancía de órdenes aprobadas o parcialmente recibidas.')
        items = {it.pk: it for it in orden_b.items.select_related('producto')}
        filas = []
        for item_id, cant in cantidades.items():
            if not cant:
                continue
            item = items.get(int(item_id))
            if item is None:
                raise ValueError('La recepción incluye un producto que no pertenece a la orden.')
            if cant < 0:
                raise ValueError('Las cantidades recibidas no pueden ser negativas.')
            if cant > item.cantidad_pendiente:
                raise ValueError(
                    f'"{item.producto.nombre}": no puedes recibir {cant}; pendiente {item.cantidad_pendiente}.')
            filas.append((item, cant))
        if not filas:
            raise ValueError('Indica al menos una cantidad a recibir.')
        rec = RecepcionOrden.objects.create(
            empresa=orden_b.empresa, orden=orden_b, numero=siguiente_consecutivo(orden_b.empresa, 'REC'),
            bodega=bodega or orden_b.bodega, recibido_por=usuario, numero_remision=numero_remision,
            observaciones=observaciones,
        )
        for item, cant in filas:
            ItemRecepcion.objects.create(recepcion=rec, item_orden=item, cantidad=cant)
    return rec


def confirmar_recepcion(recepcion, usuario):
    """Confirma la recepción: ingresa el stock (una sola vez) y actualiza el
    estado de la orden. Idempotente ante doble clic: la segunda llamada
    encuentra la recepción ya CONFIRMADA (fila bloqueada) y falla sin mover
    nada; además el kardex usa una clave única por línea."""
    with transaction.atomic():
        rec = RecepcionOrden.objects.select_for_update().get(pk=recepcion.pk)
        if rec.estado != RecepcionOrden.Estado.BORRADOR:
            raise ValueError(f'La recepción {rec.numero} ya fue confirmada o anulada.')
        orden = _bloquear_orden(rec.orden)
        if not orden.es_recibible:
            raise ValueError('La orden ya no admite recepciones.')
        anterior = orden.estado
        for it in rec.items.select_related('item_orden__producto'):
            item = ItemOrdenCompra.objects.select_for_update().get(pk=it.item_orden_id)
            if it.cantidad > item.cantidad_pendiente:
                raise ValueError(
                    f'"{item.producto.nombre}": la cantidad ({it.cantidad}) supera lo pendiente '
                    f'({item.cantidad_pendiente}).')
            if item.producto.inventariable:
                pe = inventory_services.registrar_entrada_inventario(
                    item.producto, orden.empresa, it.cantidad, item.costo_unitario)
                inventory_services.registrar_movimiento_pe(
                    pe, it.cantidad, 'compra', usuario=usuario, costo=item.costo_unitario,
                    documento=rec.numero, detalle=f'Recepción de la orden {orden.numero}',
                    clave=f'oc-rec:{rec.pk}:{it.pk}', bodega=rec.bodega, estricta=True,
                )
            item.cantidad_recibida += it.cantidad
            item.save(update_fields=['cantidad_recibida'])
        rec.estado = RecepcionOrden.Estado.CONFIRMADA
        rec.fecha_confirmacion = timezone.now()
        rec.recibido_por = usuario
        rec.save(update_fields=['estado', 'fecha_confirmacion', 'recibido_por'])
        completa = all(i.cantidad_pendiente == 0 for i in orden.items.all())
        orden.estado = E.RECIBIDA if completa else E.PARCIAL
        orden.save(update_fields=['estado'])
        registrar_historial(orden, usuario, 'Recepción confirmada', anterior,
                            f'{rec.numero}: {sum(i.cantidad for i in rec.items.all())} unidad(es)')
    recepcion.refresh_from_db()
    return rec


def anular_recepcion_borrador(recepcion, usuario):
    with transaction.atomic():
        rec = RecepcionOrden.objects.select_for_update().get(pk=recepcion.pk)
        if rec.estado != RecepcionOrden.Estado.BORRADOR:
            raise ValueError('Solo se pueden anular recepciones en borrador.')
        rec.estado = RecepcionOrden.Estado.ANULADA
        rec.save(update_fields=['estado'])
        registrar_historial(rec.orden, usuario, 'Recepción anulada', rec.orden.estado, rec.numero)
    return rec


def generar_factura(recepciones, usuario, *, forma_pago, metodo_pago=None, numero_factura_proveedor='',
                    sesion_caja=None, observaciones=''):
    """Genera y confirma la `Compra` (factura del proveedor) de una o varias
    recepciones confirmadas de la MISMA orden y aún sin facturar.

    Reutiliza `confirmar_compra(omitir_inventario=True)`: contado → caja del
    día (`registrar_compra_en_caja`) o método con saldo (`tesoreria`);
    crédito → `CuentaPorPagar` con vencimiento según la condición del
    proveedor. El stock NO se vuelve a mover.
    """
    recepciones = list(recepciones)
    if not recepciones:
        raise ValueError('Selecciona al menos una recepción para facturar.')
    with transaction.atomic():
        recs = list(RecepcionOrden.objects.select_for_update().filter(pk__in=[r.pk for r in recepciones]))
        orden = recs[0].orden
        for r in recs:
            if r.orden_id != orden.pk:
                raise ValueError('Todas las recepciones deben pertenecer a la misma orden.')
            if r.estado != RecepcionOrden.Estado.CONFIRMADA:
                raise ValueError(f'La recepción {r.numero} no está confirmada.')
            if r.compra_id:
                raise ValueError(f'La recepción {r.numero} ya fue facturada.')
        compra = Compra.objects.create(
            empresa=orden.empresa, proveedor=orden.proveedor, creado_por=usuario, orden_compra=orden,
            bodega=recs[0].bodega or orden.bodega, forma_pago=forma_pago, metodo_pago=metodo_pago,
            numero_factura_proveedor=numero_factura_proveedor,
            iva_porcentaje=orden.iva_porcentaje, descuento_porcentaje=orden.descuento_porcentaje,
            observaciones=observaciones or f'Factura de la orden {orden.numero} ({", ".join(r.numero for r in recs)})',
        )
        subtotal_rec = Decimal('0')
        for r in recs:
            for it in r.items.select_related('item_orden__producto'):
                io = it.item_orden
                desc = (io.descuento_unitario * it.cantidad).quantize(Decimal('0.01'))
                ic = ItemCompra.objects.create(compra=compra, producto=io.producto, cantidad=it.cantidad,
                                               costo_unitario=io.costo_unitario, descuento=desc)
                subtotal_rec += ic.subtotal
        if not orden.descuento_porcentaje and orden.descuento_valor and orden.subtotal:
            # Descuento global fijo: se prorratea según lo facturado.
            compra.descuento_valor = (orden.descuento_valor * subtotal_rec / orden.subtotal).quantize(Decimal('0.01'))
        compra.recalcular()
        confirmar_compra(compra, sesion_caja=sesion_caja, usuario=usuario, omitir_inventario=True)
        RecepcionOrden.objects.filter(pk__in=[r.pk for r in recs]).update(compra=compra)
        registrar_historial(orden, usuario, 'Factura registrada', orden.estado,
                            f'{compra.numero} ({compra.get_forma_pago_display()}) por {compra.total}')
    return compra

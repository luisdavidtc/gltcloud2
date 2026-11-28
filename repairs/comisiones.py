from decimal import ROUND_HALF_UP, Decimal

from django.db import transaction
from django.db.models import OuterRef, Subquery, Sum

from accounting import services as contabilidad
from accounting.models import CuentaContable, OrigenAsiento
from accounting.services_movimientos import registrar_asiento_desde_origen
from cashregister.daily import fecha_operacion
from company import tesoreria
from creditos.models import Credito
from ingresos_egresos.services import metodos_disponibles
from ingresos_egresos.services import mover_dinero
from sales.models import NotaVenta, Sale

from .models import ComisionReparacion, DescuentoComision, LiquidacionComision, RepairOrder, TecnicoServicio

CERO = Decimal('0.00')


def causar_comision(orden, tecnico, tiene_repuestos):
    if tiene_repuestos:
        lineas = orden.venta.items.filter(
            producto__categoria_id=tecnico.categoria_id,
            producto__disponibilidad__empresa=orden.empresa,
        )
        ganancia = sum((item.base_gravable - item.precio_compra * item.cantidad for item in lineas), CERO)
    else:
        ganancia = orden.mano_obra
    base = max(CERO, ganancia - (orden.costo_directo or CERO))
    valor = (base * tecnico.porcentaje / 100).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
    if valor > 0:
        ComisionReparacion.objects.create(
            orden=orden, tecnico=tecnico, categoria=tecnico.categoria.nombre,
            porcentaje=tecnico.porcentaje, base=base, valor=valor,
        )


def comisiones_con_estado(tecnico):
    devoluciones = NotaVenta.objects.filter(tipo=NotaVenta.Tipo.CREDITO, venta_id=OuterRef('orden__venta_id'))
    totales = devoluciones.order_by().values('venta_id').annotate(total=Sum('valor')).values('total')
    return tecnico.comisiones.select_related('orden__venta__credito', 'liquidacion').annotate(
        total_devuelto=Subquery(totales),
    )


def anulada(comision):
    venta = comision.orden.venta
    total_devuelto = getattr(comision, 'total_devuelto', None) or CERO
    return (
        venta.estado == Sale.Estado.ANULADA
        or comision.orden.estado == RepairOrder.Estado.CANCELADO
        or (venta.total > 0 and total_devuelto >= venta.total)
    )


def estado_comision(comision):
    if anulada(comision):
        return 'Anulada'
    if comision.liquidacion_id:
        return 'Liquidada'
    venta = comision.orden.venta
    if venta.estado != Sale.Estado.COMPLETADA:
        return 'Pendiente de facturación'
    credito = getattr(venta, 'credito', None)
    if credito and (credito.estado != Credito.Estado.PAGADO or credito.saldo_pendiente > 0):
        return 'Pendiente de cobro'
    return 'Disponible'


def metodos_comision(empresa):
    return [
        metodo for metodo in metodos_disponibles(empresa)
        if metodo.codigo in ('efectivo', tesoreria.CODIGO_CAJA_MAYOR)
        or (tesoreria.clasificacion_cuenta(metodo) in ('banco', 'capital')
            and metodo.codigo not in ('addi', 'tarjeta', 'tarjeta-credito', 'tarjeta-debito'))
    ]


def cuenta_pago(empresa, metodo, cuenta_id):
    es_caja = metodo.codigo in ('efectivo', tesoreria.CODIGO_CAJA_MAYOR)
    prefijo = '1105' if es_caja else '1110'
    cfg = contabilidad.obtener_o_crear_config(empresa)
    predeterminada = cfg.cuenta_caja_id if es_caja else cfg.cuenta_banco_id
    cuenta = CuentaContable.objects.filter(
        pk=cuenta_id or predeterminada, empresa=empresa,
        codigo__startswith=prefijo, activa=True, acepta_movimiento=True,
    ).first()
    if cuenta is None:
        raise ValueError('Selecciona una cuenta contable de caja o banco que corresponda al método de pago.')
    return cuenta


@transaction.atomic
def liquidar(empresa, usuario, tecnico_id, ids, metodo_id, cuenta_id=None, gasto_id=None):
    tecnico = TecnicoServicio.objects.select_for_update().get(pk=tecnico_id, empresa=empresa)
    ordenes = tecnico.comisiones.values_list('orden_id', flat=True)
    ventas = list(RepairOrder.objects.select_for_update().filter(pk__in=ordenes).order_by('pk').values_list(
        'venta_id', flat=True,
    ))
    list(Sale.objects.select_for_update().filter(pk__in=ventas).order_by('pk'))
    list(Credito.objects.select_for_update().filter(venta_id__in=ventas).order_by('pk'))
    todas = list(comisiones_con_estado(tecnico).prefetch_related('descuentos').order_by('pk'))
    elegidas = [comision for comision in todas if comision.pk in ids]
    if not elegidas or len(elegidas) != len(ids):
        raise ValueError('Selecciona las comisiones que quieres liquidar.')
    previas = {comision.liquidacion_id for comision in elegidas}
    if len(previas) == 1 and None not in previas:
        previa = elegidas[0].liquidacion
        if previa.comisiones.count() == len(elegidas):
            return previa
    if any(estado_comision(comision) != 'Disponible' for comision in elegidas):
        raise ValueError('Alguna comisión cambió de estado. Actualiza el historial antes de liquidar.')

    bruto = sum((comision.valor for comision in elegidas), CERO)
    neto = bruto
    descuentos = []
    for comision in todas:
        if not comision.liquidacion_id or not anulada(comision):
            continue
        pendiente = comision.valor - sum((d.valor for d in comision.descuentos.all()), CERO)
        valor = min(neto, pendiente)
        if valor > 0:
            descuentos.append(DescuentoComision(comision=comision, valor=valor))
            neto -= valor

    metodo = None
    if neto > 0:
        metodo = next((m for m in metodos_comision(empresa) if str(m.pk) == str(metodo_id)), None)
        if metodo is None:
            raise ValueError('Selecciona la caja o el banco de origen.')
        cuenta = cuenta_pago(empresa, metodo, cuenta_id)
        cuentas_gasto = CuentaContable.objects.filter(
            empresa=empresa, clase='5', activa=True, acepta_movimiento=True,
        )
        gasto = (cuentas_gasto.filter(pk=gasto_id) if gasto_id
                 else cuentas_gasto.filter(codigo='5205')).first()
        if gasto is None:
            raise ValueError('Selecciona la cuenta contable del gasto por comisiones.')

    fecha = fecha_operacion(empresa)
    liquidacion = LiquidacionComision.objects.create(
        tecnico=tecnico, nombre_tecnico=tecnico.nombre, fecha=fecha, registrado_por=usuario,
        metodo=metodo, nombre_metodo=nombre_origen(metodo), bruto=bruto, descuento=bruto - neto, neto=neto,
    )
    if neto > 0:
        concepto = f'{liquidacion.numero} · Comisiones de {tecnico.nombre}'
        _, movimiento_caja, movimiento_banco = mover_dinero(
            empresa, usuario, metodo, neto, entrada=False, fecha=fecha,
            concepto=concepto, descripcion=concepto,
        )
        liquidacion.asiento = registrar_asiento_desde_origen(
            empresa, usuario, origen=OrigenAsiento.GASTO, origen_modelo='repairs.LiquidacionComision',
            origen_id=liquidacion.pk, fecha=fecha, concepto=concepto, referencia=liquidacion.numero,
            lineas=[
                {'cuenta': gasto.pk, 'debito': neto},
                {'cuenta': cuenta.pk, 'credito': neto, 'descripcion': liquidacion.nombre_metodo},
            ],
        )
        liquidacion.movimiento_caja = movimiento_caja
        liquidacion.movimiento_banco = movimiento_banco
        liquidacion.save(update_fields=['asiento', 'movimiento_caja', 'movimiento_banco'])
    ComisionReparacion.objects.filter(pk__in=ids).update(liquidacion=liquidacion)
    for descuento in descuentos:
        descuento.liquidacion = liquidacion
    DescuentoComision.objects.bulk_create(descuentos)
    return liquidacion


def nombre_origen(metodo):
    if metodo is None:
        return 'Compensación de descuentos'
    if metodo.codigo == 'efectivo':
        return 'Efectivo · Caja del día'
    if metodo.codigo == tesoreria.CODIGO_CAJA_MAYOR:
        return 'Efectivo · Caja mayor'
    return f'Transferencia · {metodo.nombre}'

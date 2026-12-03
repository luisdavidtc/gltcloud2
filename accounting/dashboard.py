"""Indicadores y actividad de la portada contable, siempre por empresa."""

from datetime import datetime, time
from decimal import Decimal

from django.db.models import Max, Sum
from django.db.models.functions import Coalesce
from django.utils import timezone

from clients.models import ClienteEmpresa
from inventory.models import MovimientoInventario
from nomina.models import EstadoLiquidacion, Liquidacion
from purchases.models import Compra, CuentaPorPagar
from sales.models import Sale


LIMITE_ACTIVIDAD = 10


def _movimiento(fecha, titulo, detalle, estado, icono, importe=None, cantidad=None):
    if isinstance(fecha, datetime):
        orden = timezone.localtime(fecha).replace(tzinfo=None)
    else:
        orden = datetime.combine(fecha, time.min)
    return {
        'orden': orden, 'fecha': fecha, 'titulo': titulo, 'detalle': detalle,
        'estado': estado, 'icono': icono, 'importe': importe, 'cantidad': cantidad,
    }


def _actividad_nomina(empresa):
    liquidaciones = Liquidacion.objects.filter(empresa=empresa, periodo__empresa=empresa)
    pendientes = liquidaciones.filter(estado=EstadoLiquidacion.CALCULADA).values('periodo_id').annotate(
        fecha=Max(Coalesce('fecha_calculo', 'fecha_creacion')), importe=Sum('neto_pagar'),
    ).order_by('-fecha', '-periodo_id')[:LIMITE_ACTIVIDAD]
    pagos = liquidaciones.filter(estado=EstadoLiquidacion.PAGADA, fecha_pago__isnull=False).values(
        'periodo_id', 'fecha_pago',
    ).annotate(importe=Sum('neto_pagar')).order_by('-fecha_pago', '-periodo_id')[:LIMITE_ACTIVIDAD]

    for fila in pendientes:
        yield _movimiento(fila['fecha'], 'Nómina por pagar', 'Nómina', 'Pendiente', 'bi-people', fila['importe'])
    for fila in pagos:
        yield _movimiento(fila['fecha_pago'], 'Pago de nómina', 'Nómina', 'Pagado', 'bi-people', fila['importe'])


def contexto_dashboard(empresa):
    hoy = timezone.localdate()
    ventas = Sale.objects.filter(empresa=empresa, estado=Sale.Estado.COMPLETADA)
    total_ventas = ventas.filter(fecha__date__range=(hoy.replace(day=1), hoy)).aggregate(total=Sum('total'))['total']
    por_cobrar = ClienteEmpresa.objects.filter(empresa=empresa, activo=True, saldo_utilizado__gt=0).aggregate(
        total=Sum('saldo_utilizado'),
    )['total']
    por_pagar = CuentaPorPagar.objects.filter(compra__empresa=empresa, estado__in=(
        CuentaPorPagar.Estado.PENDIENTE, CuentaPorPagar.Estado.PARCIAL,
    )).aggregate(total=Sum('saldo_pendiente'))['total']

    actividad = [
        _movimiento(venta.fecha, 'Venta POS', venta.numero, 'Completado', 'bi-bag-check', venta.total)
        for venta in ventas.order_by('-fecha', '-pk')[:LIMITE_ACTIVIDAD]
    ]
    compras = Compra.objects.filter(empresa=empresa, estado=Compra.Estado.CONFIRMADA).select_related('proveedor')
    compras = compras.annotate(fecha_actividad=Coalesce('fecha_confirmacion', 'fecha')).order_by('-fecha_actividad', '-pk')
    for compra in compras[:LIMITE_ACTIVIDAD]:
        pagada = compra.forma_pago == Compra.FormaPago.CONTADO or compra.estado_pago == Compra.EstadoPago.PAGADA
        proveedor = compra.proveedor.nombre_comercial or compra.proveedor.razon_social
        actividad.append(_movimiento(compra.fecha_actividad, 'Compra a proveedor', proveedor,
                                     'Pagado' if pagada else 'Pendiente', 'bi-box-seam', compra.total))

    # Las líneas de kardex generadas por una venta o compra ya tienen su documento en la lista.
    origen = MovimientoInventario.Origen
    inventario = MovimientoInventario.objects.filter(empresa=empresa).exclude(
        origen__in=(origen.VENTA, origen.COMPRA),
    ).select_related('producto').order_by('-fecha', '-pk')
    for movimiento in inventario[:LIMITE_ACTIVIDAD]:
        actividad.append(_movimiento(movimiento.fecha, movimiento.get_origen_display(), movimiento.producto.nombre,
                                     'Completado', 'bi-boxes', cantidad=movimiento.cantidad))
    actividad.extend(_actividad_nomina(empresa))
    actividad.sort(key=lambda movimiento: movimiento['orden'], reverse=True)

    return {
        'kpis': (
            ('Total ventas del mes', total_ventas or Decimal('0'), 'bi-graph-up-arrow'),
            ('Por cobrar', por_cobrar or Decimal('0'), 'bi-receipt'),
            ('Por pagar', por_pagar or Decimal('0'), 'bi-wallet2'),
        ),
        'actividad': actividad[:LIMITE_ACTIVIDAD],
    }

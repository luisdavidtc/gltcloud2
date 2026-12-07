"""Bloques de análisis comercial para el resumen de Tienda Online."""

from datetime import datetime, time, timedelta
from decimal import Decimal

from django.db.models import Count, DecimalField, F, OuterRef, Subquery, Sum
from django.db.models.functions import Coalesce, ExtractHour, ExtractIsoWeekDay
from django.utils import timezone

from sales.models import NotaVenta, Sale

from .analitica_models import CarritoMedido
from .models import PedidoOnline, PedidoOnlineItem
from .resumen import zona_empresa


def contexto_panel_comercial(empresa, inicio, fin):
    zona = zona_empresa(empresa)
    desde = datetime.combine(inicio, time.min, tzinfo=zona)
    hasta = datetime.combine(fin + timedelta(days=1), time.min, tzinfo=zona)
    creditos = (
        NotaVenta.objects.filter(empresa=empresa, venta_id=OuterRef('venta_id'), tipo=NotaVenta.Tipo.CREDITO)
        .order_by().values('venta_id').annotate(total=Sum('valor')).values('total')
    )
    pedidos = (
        PedidoOnline.objects.filter(
            empresa=empresa, venta__estado=Sale.Estado.COMPLETADA,
            venta__fecha__gte=desde, venta__fecha__lt=hasta,
        ).exclude(estado=PedidoOnline.Estado.CANCELADO)
        .annotate(neto=F('venta__total') - Coalesce(Subquery(creditos), 0, output_field=DecimalField()))
        .filter(neto__gt=0)
    )
    mas_vendidos = list(
        PedidoOnlineItem.objects.filter(pedido_id__in=pedidos.values('pk'))
        .order_by().values('producto_id', 'producto__nombre').annotate(importe=Sum('subtotal'), unidades=Sum('cantidad'))
        .order_by('-importe', 'producto_id')[:8]
    )
    por_hora = {
        (fila['dia'], fila['hora']): fila
        for fila in pedidos.order_by().annotate(
            dia=ExtractIsoWeekDay('venta__fecha', tzinfo=zona), hora=ExtractHour('venta__fecha', tzinfo=zona),
        ).values('dia', 'hora').annotate(importe=Sum('neto'), cantidad=Count('pk'))
    }
    max_importe = max((fila['importe'] for fila in por_hora.values()), default=1) or 1
    max_cantidad = max((fila['cantidad'] for fila in por_hora.values()), default=1) or 1
    mapa = []
    for indice, nombre in enumerate(('Lun', 'Mar', 'Mié', 'Jue', 'Vie', 'Sáb', 'Dom'), start=1):
        celdas = []
        for hora in range(24):
            datos = por_hora.get((indice, hora), {})
            importe, cantidad = datos.get('importe', 0), datos.get('cantidad', 0)
            celdas.append({
                'hora': hora, 'importe': importe, 'cantidad': cantidad,
                'intensidad_ventas': round(100 * importe / max_importe),
                'intensidad_pedidos': round(100 * cantidad / max_cantidad),
            })
        mapa.append({'nombre': nombre, 'celdas': celdas})

    carritos = CarritoMedido.objects.filter(empresa=empresa)
    finalizados = carritos.filter(pedido__empresa=empresa, pedido__fecha_creacion__gte=desde,
                                  pedido__fecha_creacion__lt=hasta).count()
    abandonados = carritos.filter(
        pedido__isnull=True, importe__gt=0, actualizado__gte=desde,
        actualizado__lt=min(hasta, timezone.now() - timedelta(hours=1)),
    ).aggregate(cantidad=Count('pk'), importe=Sum('importe'))
    total = finalizados + abandonados['cantidad']
    return {
        'mas_vendidos': mas_vendidos, 'mapa_horas': mapa,
        'carritos_finalizados': finalizados, 'carritos_abandonados': abandonados['cantidad'],
        'importe_abandonado': abandonados['importe'] or Decimal('0'),
        'porcentaje_finalizados': 100 * finalizados / total if total else None,
    }

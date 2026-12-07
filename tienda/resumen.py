"""Métricas y guía del resumen de la Tienda Online."""

from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django.db.models import Sum
from django.db.models.functions import TruncDate
from django.utils import timezone

from inventory.models import ProductoEmpresa
from sales.models import Sale

from . import services
from .models import PedidoOnline

PERIODOS = (7, 30, 90)


def resumen_periodo(empresa, valor):
    dias = next((dias for dias in PERIODOS if str(dias) == valor), 30)
    try:
        zona = ZoneInfo(empresa.zona_horaria)
    except (ValueError, ZoneInfoNotFoundError):
        zona = timezone.get_default_timezone()
    fin = timezone.localdate(timezone=zona)
    inicio = fin - timedelta(days=dias - 1)
    inicio_anterior = inicio - timedelta(days=dias)
    despues = fin + timedelta(days=1)

    def medianoche(fecha):
        return datetime.combine(fecha, time.min, tzinfo=zona)

    pedidos = PedidoOnline.objects.filter(
        empresa=empresa, fecha_creacion__gte=medianoche(inicio), fecha_creacion__lt=medianoche(despues),
    )
    ventas = (
        PedidoOnline.objects.filter(
            empresa=empresa, venta__estado=Sale.Estado.COMPLETADA,
            venta__fecha__gte=medianoche(inicio_anterior), venta__fecha__lt=medianoche(despues),
        )
        .order_by().annotate(dia=TruncDate('venta__fecha', tzinfo=zona))
        .values('dia').annotate(total=Sum('venta__total'))
    )
    importes = {fila['dia']: fila['total'] for fila in ventas}
    serie = [
        {'fecha': inicio + timedelta(days=i), 'anterior': inicio_anterior + timedelta(days=i),
         'total': importes.get(inicio + timedelta(days=i), 0),
         'total_anterior': importes.get(inicio_anterior + timedelta(days=i), 0)}
        for i in range(dias)
    ]
    return {
        'periodos': PERIODOS, 'dias': dias, 'inicio': inicio, 'fin': fin, 'serie': serie,
        'ventas_facturadas': sum(fila['total'] for fila in serie),
        'ventas_anteriores': sum(fila['total_anterior'] for fila in serie),
        'maximo_grafica': max((max(fila['total'], fila['total_anterior']) for fila in serie), default=0) or 1,
        'pedidos_total': pedidos.count(),
        'pedidos_abiertos': pedidos.exclude(
            estado__in=(PedidoOnline.Estado.ENTREGADO, PedidoOnline.Estado.CANCELADO),
        ).count(),
        'recientes': pedidos.order_by('-fecha_creacion', '-id')[:10],
    }


def estado_configuracion(empresa, config, disponible):
    publicados = services.productos_publicados(empresa).count()
    marcados = ProductoEmpresa.objects.filter(empresa=empresa, visible_en_tienda=True).count()
    pasos = [
        ('Identidad', 'Carga el logo y la descripción de la tienda.',
         bool((config.logo or empresa.logo) and config.descripcion.strip()), 'tienda:diseno', '?seccion=identidad'),
        ('Catálogo', f'{publicados} productos disponibles para comprar.',
         publicados > 0, 'tienda:catalogo', ''),
        ('Formas de pago', 'Configura el cobro en línea o las instrucciones del pago manual.',
         bool(config.pago_en_linea_disponible or (config.pago_manual_permitido and config.instrucciones_pago.strip())),
         'tienda:pagos', ''),
        ('Envío o recogida', 'Habilita al menos una forma de entrega.',
         config.permite_envio or config.permite_recogida, 'tienda:configuracion', ''),
        ('Publicación', 'Abre la tienda al público cuando esté preparada.',
         disponible, 'tienda:configuracion', ''),
    ]
    return {
        'pasos_tienda': [{'nombre': nombre, 'detalle': detalle, 'listo': listo, 'ruta': ruta, 'query': query}
                        for nombre, detalle, listo, ruta, query in pasos],
        'pasos_listos': sum(paso[2] for paso in pasos),
        'cantidad_pasos': len(pasos),
        'productos_pendientes': marcados - publicados,
    }

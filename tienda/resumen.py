"""Métricas y guía del resumen de la Tienda Online."""

from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django.db.models import Count, DecimalField, F, OuterRef, Subquery, Sum
from django.db.models.functions import Coalesce, TruncDate
from django.utils import timezone

from inventory.models import ProductoEmpresa
from sales.models import NotaVenta, Sale

from . import services
from .analitica_models import CarritoMedido, VisitaTienda
from .models import PedidoOnline

PERIODOS = (7, 30, 90)


def zona_empresa(empresa):
    try:
        return ZoneInfo(empresa.zona_horaria)
    except (ValueError, ZoneInfoNotFoundError):
        return timezone.get_default_timezone()


def resumen_periodo(empresa, valor):
    dias = next((dias for dias in PERIODOS if str(dias) == valor), 30)
    zona = zona_empresa(empresa)
    fin = timezone.localdate(timezone=zona)
    inicio = fin - timedelta(days=dias - 1)
    inicio_anterior = inicio - timedelta(days=dias)
    despues = fin + timedelta(days=1)

    def medianoche(fecha):
        return datetime.combine(fecha, time.min, tzinfo=zona)

    pedidos = PedidoOnline.objects.filter(
        empresa=empresa, fecha_creacion__gte=medianoche(inicio), fecha_creacion__lt=medianoche(despues),
    )
    creditos = (
        NotaVenta.objects.filter(empresa=empresa, venta_id=OuterRef('venta_id'), tipo=NotaVenta.Tipo.CREDITO)
        .order_by().values('venta_id').annotate(total=Sum('valor')).values('total')
    )
    ventas = (
        PedidoOnline.objects.filter(
            empresa=empresa, venta__estado=Sale.Estado.COMPLETADA,
            venta__fecha__gte=medianoche(inicio_anterior), venta__fecha__lt=medianoche(despues),
        ).exclude(estado=PedidoOnline.Estado.CANCELADO)
        .annotate(neto=F('venta__total') - Coalesce(Subquery(creditos), 0, output_field=DecimalField()))
        .filter(neto__gt=0)
    )
    ventas_diarias = {
        fila['dia']: fila for fila in ventas.order_by().annotate(dia=TruncDate('venta__fecha', tzinfo=zona))
        .values('dia').annotate(total=Sum('neto'), cantidad=Count('pk'))
    }
    visitas = VisitaTienda.objects.filter(empresa=empresa, dia__range=(inicio_anterior, fin))
    visitas_diarias = dict(visitas.order_by().values('dia').annotate(n=Count('pk')).values_list('dia', 'n'))
    visitantes = visitas.filter(dia__gte=inicio).order_by().values('visitante').distinct()
    total_visitantes = visitantes.count()
    ventas_actuales = ventas.filter(venta__fecha__gte=medianoche(inicio))
    con_visita = ventas_actuales.filter(carrito_medido__empresa=empresa, carrito_medido__visitante__in=visitantes)
    compradores = con_visita.order_by().values('carrito_medido__visitante').distinct().count()
    pendientes = CarritoMedido.objects.filter(
        empresa=empresa, pedido__isnull=True, importe__gt=0, actualizado__gte=medianoche(inicio),
        actualizado__lt=min(medianoche(despues), timezone.now() - timedelta(hours=1)),
    ).aggregate(cantidad=Count('pk'), total=Sum('importe'))
    serie = []
    for i in range(dias):
        fecha, anterior = inicio + timedelta(days=i), inicio_anterior + timedelta(days=i)
        actual = ventas_diarias.get(fecha, {})
        serie.append({
            'fecha': fecha, 'anterior': anterior,
            'total': actual.get('total', 0), 'total_anterior': ventas_diarias.get(anterior, {}).get('total', 0),
            'facturados': actual.get('cantidad', 0),
            'visitas': visitas_diarias.get(fecha, 0), 'visitas_anteriores': visitas_diarias.get(anterior, 0),
        })
    importe_total = sum(fila['total'] for fila in serie)
    facturados = sum(fila['facturados'] for fila in serie)
    return {
        'periodos': PERIODOS, 'dias': dias, 'inicio': inicio, 'fin': fin, 'serie': serie,
        'ventas_facturadas': importe_total,
        'pedidos_facturados': facturados,
        'ticket_promedio': importe_total / facturados if facturados else None,
        'visitantes': total_visitantes,
        'visitantes_anteriores': visitas.filter(dia__lt=inicio).order_by().values('visitante').distinct().count(),
        'compradores': compradores,
        'conversion': compradores * 100 / total_visitantes if total_visitantes else None,
        'facturados_sin_visita': facturados - con_visita.count(),
        'carritos_abandonados': pendientes['cantidad'],
        'importe_abandonado': pendientes['total'] or 0,
        'maximo_visitantes': max(max(fila['visitas'], fila['visitas_anteriores']) for fila in serie) or 1,
        'maximo_pedidos': max(fila['facturados'] for fila in serie) or 1,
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

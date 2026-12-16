from datetime import date, timedelta
from decimal import Decimal

from django.core.cache import cache
from django.db.models import Count, Exists, F, OuterRef, Q, Sum
from django.db.models.functions import TruncDate
from django.utils import timezone

from cashregister.models import CashSession
from cashregister.daily import fecha_operacion
from core.modulos import empresa_tiene_modulo
from creditos.models import Credito
from gastronomia.models import ConfiguracionSalon, LineaSalon, MesaSalon, PedidoSalon, PlatoMenu
from ingresos_egresos.models import Estado, Gasto
from inventory.models import ProductoEmpresa
from repairs.models import GarantiaServicio, RepairOrder
from sales.models import Sale, SaleItem
from security.privilegios import tiene_permiso


PROGRAMAS = {
    'gastronomia': ('mesas', 'cuentas', 'inventario'),
    'tienda_sencilla': ('caja', 'inventario', 'facturas'),
    'mayorista': ('cartera', 'vencidas', 'inventario'),
    'ventas_servicios': ('reparacion', 'entregas', 'garantia', 'tecnico'),
}


def moneda(valor):
    return '$' + f'{int(valor or 0):,}'.replace(',', '.')


def tarjeta(label, valor, icono, detalle='', alerta=False, anterior=None):
    cambio = None
    if anterior is not None and anterior > 0:
        cambio = round((valor - anterior) * 100 / anterior, 1)
    return {'label': label, 'valor': valor, 'icono': icono, 'detalle': detalle, 'alerta': alerta, 'cambio': cambio}


def periodo_activo(request):
    valor = request.GET.get('periodo', 'hoy')
    return valor if valor in ('hoy', 'semana', 'mes') else 'hoy'


def rango(periodo, hoy):
    return {'hoy': hoy, 'semana': hoy - timedelta(days=6), 'mes': hoy.replace(day=1)}[periodo], hoy


def ventas_de(request, permiso):
    if not empresa_tiene_modulo(request.empresa, 'ventas'):
        return None
    qs = Sale.objects.filter(empresa=request.empresa, estado=Sale.Estado.COMPLETADA)
    if request.rol_en_empresa == 'cajero':
        return qs.filter(vendedor=request.user) if permiso('caja.ver') else None
    return qs if permiso('ventas.ver') else None


def resumen_operativo(request, claves, permiso, ventas, bajo):
    empresa = request.empresa
    datos = {}
    if 'inventario' in claves and bajo is not None:
        cantidad = bajo.count()
        datos['inventario'] = tarjeta('Inventario bajo', cantidad, 'bi-exclamation-triangle', alerta=bool(cantidad))
    if 'caja' in claves and permiso('caja.ver') and empresa_tiene_modulo(empresa, 'caja'):
        abierta = CashSession.objects.filter(
            empresa=empresa, usuario=request.user, estado=CashSession.Estado.ABIERTA,
            business_date=fecha_operacion(empresa),
        ).exists()
        datos['caja'] = tarjeta('Mi caja', 'Abierta' if abierta else 'Cerrada', 'bi-cash-stack')
    if 'facturas' in claves and ventas is not None:
        datos['facturas'] = tarjeta('Ventas completadas', ventas.count(), 'bi-receipt')
    if 'cartera' in claves and permiso('creditos.reportes') and empresa_tiene_modulo(empresa, 'creditos'):
        creditos = Credito.objects.filter(empresa=empresa, tipo=Credito.Tipo.CREDITO, estado=Credito.Estado.ACTIVO)
        datos['cartera'] = tarjeta('Cartera por cobrar', moneda(creditos.aggregate(total=Sum('saldo_pendiente'))['total']), 'bi-wallet2')
        vencidas = creditos.filter(fecha_vencimiento__lt=timezone.localdate(), saldo_pendiente__gt=0).count()
        datos['vencidas'] = tarjeta('Créditos vencidos', vencidas, 'bi-calendar-x', alerta=bool(vencidas))
    if 'mesas' in claves and permiso('gastronomia.panel') and empresa_tiene_modulo(empresa, 'gastronomia'):
        if ConfiguracionSalon.objects.filter(empresa=empresa, activo=True).exists():
            mesas = MesaSalon.objects.filter(zona__empresa=empresa, zona__activa=True, activa=True)
            abiertas = mesas.aggregate(
                total=Count('pk', distinct=True),
                ocupadas=Count('pk', distinct=True, filter=Q(pedidos__empresa=empresa, pedidos__estado__in=(PedidoSalon.Estado.ABIERTO, PedidoSalon.Estado.CUENTA))),
                solicitadas=Count('pk', distinct=True, filter=Q(pedidos__empresa=empresa, pedidos__estado=PedidoSalon.Estado.CUENTA)),
            )
            datos['mesas'] = tarjeta('Mesas ocupadas', f"{abiertas['ocupadas']} de {abiertas['total']}", 'bi-grid')
            datos['cuentas'] = tarjeta('Cuentas solicitadas', abiertas['solicitadas'], 'bi-bell')
    if 'reparacion' in claves and permiso('servicio.ver') and empresa_tiene_modulo(empresa, 'reparaciones'):
        ordenes = RepairOrder.objects.filter(empresa=empresa)
        cifras = ordenes.aggregate(
            reparacion=Count('pk', filter=~Q(estado=RepairOrder.Estado.ENTREGADO)),
            entregas=Count('pk', filter=Q(estado=RepairOrder.Estado.REPARADO)),
        )
        datos['reparacion'] = tarjeta('Equipos en reparación', cifras['reparacion'], 'bi-tools')
        datos['entregas'] = tarjeta('Listos para entregar', cifras['entregas'], 'bi-box-seam')
        tecnico = (ordenes.exclude(estado__in=(RepairOrder.Estado.ENTREGADO, RepairOrder.Estado.CANCELADO))
                   .filter(tecnico_servicio__empresa=empresa).values('tecnico_servicio__nombre')
                   .annotate(carga=Count('pk')).order_by('-carga', 'tecnico_servicio__nombre').first())
        if tecnico:
            datos['tecnico'] = tarjeta('Técnico con más carga', tecnico['tecnico_servicio__nombre'],
                                      'bi-person-gear', f"{tecnico['carga']} órdenes abiertas")
        datos['garantia'] = tarjeta('Garantías de servicio', GarantiaServicio.objects.filter(empresa=empresa).count(), 'bi-shield-check')
    return [datos[clave] for clave in claves if clave in datos]


def resultados(ventas, hoy, limites, incluye_utilidad, periodo, es_cajero):
    desde, hasta = limites
    inicio_mes = hoy.replace(day=1)
    fin_anterior = inicio_mes - timedelta(days=1)
    inicio_anterior = fin_anterior.replace(day=1)
    comparable = min(fin_anterior, inicio_anterior + timedelta(days=hoy.day - 1))
    lapso = (hasta - desde).days + 1
    filtros = {
        'dia': Q(fecha__date=hoy), 'ayer': Q(fecha__date=hoy - timedelta(days=1)),
        'mes': Q(fecha__date__gte=inicio_mes), 'mes_anterior': Q(fecha__date__range=(inicio_anterior, comparable)),
        'periodo': Q(fecha__date__range=limites),
        'periodo_anterior': Q(fecha__date__range=(desde - timedelta(days=lapso), desde - timedelta(days=1))),
    }
    campos = {nombre: Sum('total', filter=filtro) for nombre, filtro in filtros.items()}
    campos.update({f'n_{nombre}': Count('pk', filter=filtros[nombre]) for nombre in ('periodo', 'periodo_anterior')})
    if incluye_utilidad:
        campos.update(ganancia_actual=Sum('ganancia', filter=filtros['mes']),
                      ganancia_anterior=Sum('ganancia', filter=filtros['mes_anterior']))
    datos = {k: v or Decimal('0') for k, v in ventas.aggregate(**campos).items()}

    def importe(label, actual, anterior, icono, detalle):
        definicion = tarjeta(label, actual, icono, detalle, anterior=anterior)
        definicion['valor'] = moneda(actual)
        return definicion

    prefijo = 'Mis ventas' if es_cajero else 'Ventas'
    tarjetas = [
        importe(f'{prefijo} del día', datos['dia'], datos['ayer'], 'bi-cart-check', 'Frente a ayer'),
        importe(f'{prefijo} del mes', datos['mes'], datos['mes_anterior'], 'bi-graph-up-arrow', 'Frente al mismo tramo del mes anterior'),
    ]
    if incluye_utilidad:
        tarjetas.append(importe('Ganancia del mes', datos['ganancia_actual'], datos['ganancia_anterior'], 'bi-cash-stack',
                                 'Frente al mismo tramo del mes anterior'))
    ticket = datos['periodo'] / datos['n_periodo'] if datos['n_periodo'] else 0
    ticket_anterior = datos['periodo_anterior'] / datos['n_periodo_anterior'] if datos['n_periodo_anterior'] else 0
    sufijo = {'hoy': 'hoy', 'semana': 'últimos 7 días', 'mes': 'mes en curso'}[periodo]
    tarjetas.append(importe('Ticket promedio', ticket, ticket_anterior, 'bi-receipt', sufijo))
    return tarjetas


def curva(request, ventas, hoy, incluye_utilidad):
    inicio = hoy - timedelta(days=29 if request.GET.get('grafico') == '30' else 6)
    try:
        desde = date.fromisoformat(request.GET.get('desde', inicio.isoformat()))
        hasta = date.fromisoformat(request.GET.get('hasta', hoy.isoformat()))
        if desde > hasta:
            raise ValueError
    except ValueError:
        desde, hasta = inicio, hoy
    cantidad = (hasta - desde).days + 1
    paso = (cantidad + 89) // 90
    clave = (f'dashboard:v1:curva:{request.empresa.pk}:{request.user.pk}:'
             f'{request.rol_en_empresa}:{int(incluye_utilidad)}:{desde}:{hasta}:{timezone.get_current_timezone_name()}')
    cacheado = cache.get(clave)
    if cacheado is not None:
        return cacheado
    campos = {'total': Sum('total')}
    if incluye_utilidad:
        campos['ganancia_dia'] = Sum('ganancia')
    datos = {fila['dia']: fila for fila in ventas.filter(fecha__date__range=(desde, hasta))
             .annotate(dia=TruncDate('fecha')).values('dia').annotate(**campos).order_by()}
    grafico = {'labels': [], 'ventas': []}
    if incluye_utilidad:
        gastos = dict(Gasto.objects.filter(empresa=request.empresa, estado=Estado.CONFIRMADO, fecha__range=(desde, hasta))
                      .values('fecha').annotate(total=Sum('valor')).order_by().values_list('fecha', 'total'))
        grafico['utilidad'] = []
    for offset in range(0, cantidad, paso):
        dias = [desde + timedelta(days=i) for i in range(offset, min(offset + paso, cantidad))]
        etiqueta = dias[0].strftime('%d/%m')
        grafico['labels'].append(etiqueta if len(dias) == 1 else f"{etiqueta} – {dias[-1].strftime('%d/%m')}")
        grafico['ventas'].append(float(sum(datos.get(dia, {}).get('total', 0) for dia in dias)))
        if incluye_utilidad:
            grafico['utilidad'].append(float(sum(datos.get(dia, {}).get('ganancia_dia', 0) - gastos.get(dia, 0) for dia in dias)))
    cache.set(clave, grafico, 30)
    return grafico


def indicadores(request):
    empresa = request.empresa
    hoy = timezone.localdate()
    periodo = periodo_activo(request)
    limites = rango(periodo, hoy)

    def permiso(codigo):
        return tiene_permiso(request, codigo)

    ventas = ventas_de(request, permiso)
    incluye_utilidad = bool(request.user.es_dueno and request.rol_en_empresa == 'admin')
    claves = PROGRAMAS.get(empresa.programa, ('inventario', 'facturas'))
    bajo = None
    if request.rol_en_empresa == 'cajero':
        claves = tuple(clave for clave in claves if clave == 'caja')
    if 'inventario' in claves and permiso('inventario.ver') and empresa_tiene_modulo(empresa, 'inventario'):
        bajo = ProductoEmpresa.objects.filter(
            empresa=empresa, producto__empresa=empresa, stock__lte=F('stock_minimo'),
        )
    top = []
    if ventas is not None:
        items = SaleItem.objects.filter(venta__in=ventas.filter(fecha__date__range=limites))
        if empresa.programa == 'gastronomia':
            items = items.filter(producto_id__in=PlatoMenu.objects.filter(
                producto_empresa__empresa=empresa,
            ).values('producto_empresa__producto_id'))
        top = list(items.values('producto__nombre', 'producto_id').annotate(
            cantidad=Sum('cantidad'),
        ).order_by('-cantidad', 'producto_id')[:5])
    grafico = curva(request, ventas, hoy, incluye_utilidad) if ventas is not None else None
    filas = [] if grafico is None else [
        (etiqueta, moneda(total), moneda(utilidad) if utilidad is not None else None)
        for etiqueta, total, utilidad in zip(grafico['labels'], grafico['ventas'],
                                             grafico.get('utilidad', [None] * len(grafico['labels'])))
    ]
    canales = []
    if ventas is not None and 'mesas' in claves and empresa_tiene_modulo(empresa, 'gastronomia'):
        por_canal = (ventas.filter(fecha__date__range=limites)
                     .annotate(salon=Exists(LineaSalon.objects.filter(
                         venta_id=OuterRef('pk'), pedido__empresa=empresa, pedido__mesa__isnull=False,
                     ))).values('salon').annotate(total=Sum('total')).order_by('-salon'))
        total_canales = sum(fila['total'] for fila in por_canal)
        if total_canales > 0:
            canales = [
                {'label': 'Salón' if fila['salon'] else 'Canal no registrado',
                 'valor': moneda(fila['total']), 'porcentaje': round(100 * fila['total'] / total_canales, 1)}
                for fila in por_canal
            ]
    pendientes = {'hoy': 'Hoy', 'semana': 'Últimos 7 días', 'mes': 'Mes en curso'}
    return {
        'filas_grafico': filas, 'canales': canales, 'periodo_nombre': pendientes[periodo],
        'kpis': resultados(ventas, hoy, limites, incluye_utilidad, periodo, request.rol_en_empresa == 'cajero') if ventas is not None else [],
        'operacion': resumen_operativo(request, claves, permiso, ventas, bajo),
        'grafico': grafico,
        'top': top, 'titulo_top': 'Platos más vendidos' if empresa.programa == 'gastronomia' else 'Productos más vendidos',
        'inventario_bajo': list(bajo.order_by('stock', 'pk').values_list('producto__nombre', flat=True)[:4]) if bajo is not None else [],
        'mostrar_alertas': bajo is not None, 'periodo': periodo, 'dias_grafico': '30' if request.GET.get('grafico') == '30' else '7',
    }

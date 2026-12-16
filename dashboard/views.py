"""
Vistas de la app dashboard: panel principal con KPIs reales.

Auditoría de arquitectura multiempresa: resuelve la empresa actual con
`dashboard.tenant_utils.obtener_empresa_actual` y filtra todas las
consultas por ella — antes de esta auditoría, el dashboard mostraba
ventas/reparaciones/inventario mezclados de todas las empresas.
"""

from datetime import date, timedelta
from decimal import Decimal

from django.contrib.auth.decorators import login_required
from django.db.models import F, Sum
from django.db.models.functions import TruncDate
from django.shortcuts import redirect, render
from django.utils import timezone

from ingresos_egresos.models import Estado, Gasto
from inventory.models import Product
from repairs.models import RepairOrder
from sales.models import Sale

from .tenant_utils import obtener_empresa_actual


def _formato_moneda(valor):
    """Formatea un valor decimal como moneda colombiana."""
    valor = valor or Decimal('0')
    return '$ ' + f'{int(valor):,}'.replace(',', '.')


@login_required
def index(request):
    """Panel principal del ERP con indicadores clave (KPIs) reales, de
    la empresa actual."""
    # El Superadministrador de la plataforma (Fase C) no tiene una
    # empresa propia cuyos KPIs mostrar aquí; su panel es /superadmin/.
    # Excepción: en modo soporte (ver tenants/middleware.py y
    # platform_admin.views.soporte_entrar) sí debe ver el dashboard
    # normal, como si fuera un admin de la empresa a la que está
    # entrando a ayudar.
    if request.user.es_superadmin_plataforma and not getattr(request, 'modo_soporte', False):
        return redirect('platform_admin:dashboard')
    empresa = obtener_empresa_actual(request)
    hoy = timezone.localdate()
    inicio_mes = hoy.replace(day=1)

    completadas = Sale.objects.filter(empresa=empresa, estado=Sale.Estado.COMPLETADA)

    # Ventas del día (suma de ventas completadas hoy)
    ventas_dia = completadas.filter(fecha__date=hoy).aggregate(t=Sum('total'))['t'] or Decimal('0')

    # Ventas del mes (suma del mes actual)
    ventas_mes = completadas.filter(fecha__date__gte=inicio_mes).aggregate(t=Sum('total'))['t'] or Decimal('0')

    ver_utilidad = request.user.es_dueno and request.user.rol_en(empresa) == 'admin'

    # Equipos en reparación (órdenes que no están entregadas)
    equipos_reparacion = RepairOrder.objects.filter(empresa=empresa).exclude(
        estado=RepairOrder.Estado.ENTREGADO,
    ).count()

    # Inventario bajo (productos con stock real <= stock_minimo real,
    # ver inventory.models.ProductoEmpresa — Product.stock/stock_minimo
    # son campos heredados que ya no se actualizan). Mismo criterio que
    # antes (incluye agotados, stock=0, como "bajo").
    productos_bajo_stock = Product.objects.filter(
        empresa=empresa,
        disponibilidad__empresa=empresa,
        disponibilidad__stock__lte=F('disponibilidad__stock_minimo'),
    ).count()

    # Facturas emitidas (total de ventas completadas)
    facturas_emitidas = completadas.count()

    kpis = [
        {'label': 'Ventas del día', 'valor': _formato_moneda(ventas_dia), 'icono': 'bi-cart-check', 'color': '#2563eb'},
        {'label': 'Ventas del mes', 'valor': _formato_moneda(ventas_mes), 'icono': 'bi-graph-up-arrow', 'color': '#16a34a'},
        {'label': 'Equipos en reparación', 'valor': str(equipos_reparacion), 'icono': 'bi-tools', 'color': '#ea580c'},
        {'label': 'Inventario bajo', 'valor': str(productos_bajo_stock), 'icono': 'bi-exclamation-triangle', 'color': '#ca8a04'},
        {'label': 'Facturas emitidas', 'valor': str(facturas_emitidas), 'icono': 'bi-receipt', 'color': '#0891b2'},
    ]

    if ver_utilidad:
        ganancia_mes = completadas.filter(fecha__date__gte=inicio_mes).aggregate(t=Sum('ganancia'))['t']
        kpis.insert(2, {'label': 'Ganancia del mes', 'valor': _formato_moneda(ganancia_mes),
                        'icono': 'bi-cash-stack', 'color': '#9333ea'})

    inicio_default = hoy - timedelta(days=6)
    desde_input = request.GET.get('desde', inicio_default.isoformat())
    hasta_input = request.GET.get('hasta', hoy.isoformat())
    error_rango = ''
    try:
        desde, hasta = date.fromisoformat(desde_input), date.fromisoformat(hasta_input)
        if desde > hasta:
            raise ValueError
    except ValueError:
        desde, hasta = inicio_default, hoy
        error_rango = 'Selecciona fechas válidas. «Desde» debe ser anterior o igual a «Hasta». Se muestran los últimos 7 días.'
    total_dias = (hasta - desde).days + 1
    paso = (total_dias + 89) // 90
    dias = [desde + timedelta(days=i) for i in range(0, total_dias, paso)]
    agregados = {'total': Sum('total')}
    if ver_utilidad:
        agregados['ganancia'] = Sum('ganancia')
    ventas = {
        fila['dia']: fila
        for fila in completadas.filter(fecha__date__range=(desde, hasta))
        .annotate(dia=TruncDate('fecha')).values('dia')
        .annotate(**agregados).order_by()
    }
    grafico = {'labels': [], 'ventas': []}
    gastos = {}
    if ver_utilidad:
        gastos = dict(Gasto.objects.filter(empresa=empresa, estado=Estado.CONFIRMADO, fecha__range=(desde, hasta))
                      .values('fecha').annotate(total=Sum('valor')).order_by().values_list('fecha', 'total'))
        grafico['utilidad'] = []
    for dia in dias:
        dias_grupo = [dia + timedelta(days=i) for i in range(min(paso, (hasta - dia).days + 1))]
        final = dias_grupo[-1]
        etiqueta = dia.strftime('%d/%m/%Y')
        if final != dia:
            etiqueta += ' – ' + final.strftime('%d/%m/%Y')
        grafico['labels'].append(etiqueta)
        grafico['ventas'].append(float(sum(ventas.get(d, {}).get('total', 0) for d in dias_grupo)))
        if ver_utilidad:
            grafico['utilidad'].append(float(sum(
                ventas.get(d, {}).get('ganancia', 0) - gastos.get(d, 0) for d in dias_grupo
            )))

    from tenants.onboarding import acceso, estado_inicial
    from tenants.onboarding_pasos import pendientes

    from .asistente import disponible as asistente_disponible

    contexto = {
        'asistente_glt': asistente_disponible(request),
        'pasos_pendientes': pendientes(empresa, estado_inicial(empresa)) if acceso(request) else [],
        'kpis': kpis,
        'grafico': grafico,
        'desde_input': desde_input, 'hasta_input': hasta_input,
        'error_rango': error_rango, 'paso_grafico': paso,
        'seccion_activa': 'dashboard',
    }
    return render(request, 'dashboard/index.html', contexto)

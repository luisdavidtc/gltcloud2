"""Vistas del módulo Créditos (cartera): listado, detalle y registro de abonos.

Todas filtran por la empresa actual (`obtener_empresa_actual`) y exigen
el módulo `creditos` activo para esa empresa. Los privilegios `creditos.ver`
y `creditos.abonar` (ver `security/privilegios.py`) los aplica el
`PrivilegiosMiddleware` por nombre de URL; los roles de abajo son la regla
de siempre cuando no hay privilegios personalizados.
"""

import datetime
import uuid
from decimal import Decimal

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import F, Q, Sum
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from accounts.decorators import role_required
from clients.models import Client
from company.models import Company, InvoiceSettings, PaymentMethod
from company.utils import obtener_configuracion_empresa
from core.excel import exportar_a_excel
from core.modulos import requiere_modulo
from sales.tenant_utils import obtener_empresa_actual

from . import amortizacion, services
from .models import ESTADOS_CUOTA, ESTADOS_DEUDA, AbonoCredito, Credito, CuotaCredito, MovimientoCredito

ROLES_CREDITOS = ('admin', 'vendedor')

# Filtros del listado. 'activos' (por defecto) = toda deuda abierta.
FILTROS_ESTADO = [('activos', 'Activos (por cobrar)'), ('todos', 'Todos')] + list(ESTADOS_DEUDA.items())


def _filtrar_por_estado(qs, estado):
    hoy = timezone.localdate()
    abierto = Q(estado=Credito.Estado.ACTIVO)
    vencido = abierto & Q(fecha_vencimiento__lt=hoy)
    if estado == 'todos':
        return qs
    if estado == 'vencido':
        return qs.filter(vencido)
    if estado == 'pendiente':
        return qs.filter(abierto, saldo_pendiente=F('valor_total')).exclude(vencido)
    if estado == 'parcial':
        return qs.filter(abierto, saldo_pendiente__lt=F('valor_total')).exclude(vencido)
    if estado == 'pagado':
        return qs.filter(estado=Credito.Estado.PAGADO)
    if estado == 'anulado':
        return qs.filter(estado=Credito.Estado.ANULADO)
    return qs.filter(abierto)  # 'activos'


@login_required
@role_required(*ROLES_CREDITOS)
@requiere_modulo('creditos')
def credito_list(request):
    empresa = obtener_empresa_actual(request)
    base = Credito.objects.filter(empresa=empresa)
    qs = base.select_related('cliente', 'venta')
    q = request.GET.get('q', '').strip()
    estado = request.GET.get('estado', 'activos')
    if estado not in dict(FILTROS_ESTADO):
        estado = 'activos'
    if q:
        filtro = (
            Q(cliente__nombre__icontains=q) | Q(cliente__apellido__icontains=q)
            | Q(cliente__documento__icontains=q) | Q(cliente__telefono__icontains=q)
        )
        filtro |= Q(venta__documento_apertura__icontains=q)
        if q.isdigit():
            filtro |= Q(venta__invoice_number=int(q)) | Q(venta__pk=int(q))
        qs = qs.filter(filtro)
    qs = _filtrar_por_estado(qs, estado)

    activos = base.filter(estado=Credito.Estado.ACTIVO)
    vencidos = _filtrar_por_estado(base, 'vencido')
    prefijo = (InvoiceSettings.objects.filter(company=Company.para_empresa(empresa))
               .values_list('prefijo_facturacion', flat=True).first() or '')
    contexto = {
        'titulo': 'Créditos activos', 'seccion_activa': 'creditos',
        'creditos': Paginator(qs, 20).get_page(request.GET.get('page')),
        'q': q, 'estado_filtro': estado, 'filtros_estado': FILTROS_ESTADO,
        'prefijo_factura': prefijo,
        'total_por_cobrar': activos.aggregate(t=Sum('saldo_pendiente'))['t'] or Decimal('0'),
        'cantidad_activos': activos.count(),
        'cantidad_vencidos': vencidos.count(),
        'total_vencido': vencidos.aggregate(t=Sum('saldo_pendiente'))['t'] or Decimal('0'),
    }
    return render(request, 'creditos/credito_list.html', contexto)


@login_required
@role_required(*ROLES_CREDITOS)
@requiere_modulo('creditos')
def credito_detail(request, pk):
    empresa = obtener_empresa_actual(request)
    credito = get_object_or_404(Credito.objects.select_related('cliente', 'venta'), pk=pk, empresa=empresa)
    pagos_iniciales = [
        p for p in credito.venta.pagos.select_related('metodo_pago')
        if p.metodo_pago.codigo not in services.FORMAS_FINANCIADAS
    ]
    contexto = {
        'titulo': 'Detalle de crédito', 'seccion_activa': 'creditos', 'credito': credito,
        'abonos': credito.abonos.select_related('metodo_pago', 'registrado_por'),
        'pagos_iniciales': pagos_iniciales,
        'items': credito.venta.items.select_related('producto'),
        'metodos_pago': PaymentMethod.activos_de(empresa).exclude(codigo__in=services.FORMAS_FINANCIADAS),
        # Se renueva en cada carga de la página: un mismo envío nunca se registra dos veces.
        'referencia_abono': uuid.uuid4().hex,
    }
    if credito.tiene_plan:
        plan = services.resumen_plan(credito)
        contexto['plan'] = plan
        proxima = plan['proxima']
        contexto['valor_sugerido'] = (
            min(credito.saldo_pendiente + plan['mora_pendiente'], proxima.saldo + services.mora_causada(proxima, credito))
            if proxima else credito.saldo_pendiente
        )
        contexto['saldo_total_hoy'] = plan['saldo_total_hoy']
    else:
        contexto['valor_sugerido'] = credito.saldo_pendiente
        contexto['saldo_total_hoy'] = credito.saldo_pendiente
    return render(request, 'creditos/credito_detail.html', contexto)


@login_required
@role_required(*ROLES_CREDITOS)
@requiere_modulo('creditos')
@require_POST
def credito_abonar(request, pk):
    empresa = obtener_empresa_actual(request)
    credito = get_object_or_404(Credito, pk=pk, empresa=empresa)
    try:
        abono = services.registrar_abono(
            credito, request.user, request.POST.get('metodo_pago'), request.POST.get('valor'),
            request.POST.get('observaciones', ''), request.POST.get('referencia', ''),
            request.POST.get('tipo', 'abono'),
        )
        messages.success(
            request,
            f'Abono de ${abono.valor:,.0f} registrado. Saldo pendiente: ${abono.saldo_posterior:,.0f}.'
            + (' ¡Crédito pagado por completo!' if abono.saldo_posterior <= 0 else ''),
        )
    except ValueError as e:
        messages.error(request, str(e))
    return redirect('creditos:credito_detail', pk=credito.pk)


# ======================================================================
# Registrar crédito / plan de cuotas
# ======================================================================

def _condiciones_desde(post):
    """Condiciones del formulario del plan (con valores por defecto sanos)."""
    return services.leer_condiciones(post)


@login_required
@role_required(*ROLES_CREDITOS)
@requiere_modulo('creditos')
def credito_registrar(request):
    """Punto de entrada de 'Registrar crédito'. Todo crédito nace de una
    venta a un cliente real (así se conserva la trazabilidad con ventas,
    inventario, caja y facturación): aquí se elige la venta a crédito a la
    que se le define el plan de cuotas, o se inicia una nueva venta a
    crédito en el POS."""
    empresa = obtener_empresa_actual(request)
    q = request.GET.get('q', '').strip()
    qs = (Credito.objects.filter(empresa=empresa, estado=Credito.Estado.ACTIVO, numero_cuotas=0, saldo_pendiente__gt=0)
          .select_related('cliente', 'venta'))
    if q:
        filtro = (Q(cliente__nombre__icontains=q) | Q(cliente__apellido__icontains=q)
                  | Q(cliente__documento__icontains=q))
        filtro |= Q(venta__documento_apertura__icontains=q)
        if q.isdigit():
            filtro |= Q(venta__invoice_number=int(q)) | Q(venta__pk=int(q))
        qs = qs.filter(filtro)
    contexto = {
        'titulo': 'Registrar crédito', 'seccion_activa': 'creditos', 'q': q,
        'creditos': Paginator(qs, 20).get_page(request.GET.get('page')),
        'con_plan': Credito.objects.filter(empresa=empresa, numero_cuotas__gt=0).count(),
    }
    return render(request, 'creditos/credito_registrar.html', contexto)


@login_required
@role_required(*ROLES_CREDITOS)
@requiere_modulo('creditos')
def credito_plan(request, pk):
    """Define el plan de cuotas de un crédito: simula la tabla de
    amortización (`accion=simular`) y la guarda (`accion=guardar`)."""
    empresa = obtener_empresa_actual(request)
    credito = get_object_or_404(Credito.objects.select_related('cliente', 'venta'), pk=pk, empresa=empresa)
    if credito.estado != Credito.Estado.ACTIVO or credito.tiene_plan:
        messages.info(request, 'Este crédito ya tiene un plan de cuotas o no admite uno nuevo.')
        return redirect('creditos:credito_detail', pk=credito.pk)

    valores = request.POST if request.method == 'POST' else {}
    simulacion = None
    if request.method == 'POST':
        try:
            condiciones = _condiciones_desde(request.POST)
            if condiciones is None:
                raise ValueError('Indica el número de cuotas.')
            if request.POST.get('accion') == 'guardar':
                services.configurar_plan(credito, request.user, condiciones)
                messages.success(
                    request,
                    f'Plan de {condiciones["numero_cuotas"]} cuotas registrado. '
                    f'Primera cuota: {condiciones["fecha_primera_cuota"]:%d/%m/%Y}.',
                )
                return redirect('creditos:credito_detail', pk=credito.pk)
            filas = services.simular_plan(credito.saldo_pendiente, condiciones)
            capital, interes, total = amortizacion.totales(filas)
            simulacion = {'filas': filas, 'capital': capital, 'interes': interes, 'total': total}
        except ValueError as e:
            messages.error(request, str(e))
    contexto = {
        'titulo': 'Definir plan de cuotas', 'seccion_activa': 'creditos', 'credito': credito,
        'periodicidades': amortizacion.PERIODICIDADES, 'valores': valores, 'simulacion': simulacion,
        'hoy': timezone.localdate(),
    }
    return render(request, 'creditos/credito_plan.html', contexto)


# ======================================================================
# Cuotas
# ======================================================================

FILTROS_CUOTA = [('abiertas', 'Por cobrar (pendientes)'), ('vencidas', 'Vencidas'),
                 ('por_vencer', 'Próximas a vencer (7 días)'), ('pagadas', 'Pagadas'), ('todas', 'Todas')]


@login_required
@role_required(*ROLES_CREDITOS)
@requiere_modulo('creditos')
def cuota_list(request):
    empresa = obtener_empresa_actual(request)
    hoy = timezone.localdate()
    base = CuotaCredito.objects.filter(credito__empresa=empresa, credito__estado=Credito.Estado.ACTIVO)
    # Una cuota está pagada cuando valor_pagado >= valor_cuota + mora_cobrada.
    pagada = Q(valor_pagado__gte=F('valor_cuota') + F('mora_cobrada'))
    qs = base.select_related('credito', 'credito__cliente', 'credito__venta')
    q = request.GET.get('q', '').strip()
    estado = request.GET.get('estado', 'abiertas')
    if estado not in dict(FILTROS_CUOTA):
        estado = 'abiertas'
    if q:
        filtro = (Q(credito__cliente__nombre__icontains=q) | Q(credito__cliente__apellido__icontains=q)
                  | Q(credito__cliente__documento__icontains=q))
        filtro |= Q(credito__venta__documento_apertura__icontains=q)
        if q.isdigit():
            filtro |= Q(credito__venta__invoice_number=int(q)) | Q(credito__venta__pk=int(q))
        qs = qs.filter(filtro)
    limite = hoy + datetime.timedelta(days=7)
    if estado == 'abiertas':
        qs = qs.exclude(pagada)
    elif estado == 'vencidas':
        qs = qs.exclude(pagada).filter(fecha_vencimiento__lt=hoy)
    elif estado == 'por_vencer':
        qs = qs.exclude(pagada).filter(fecha_vencimiento__gte=hoy, fecha_vencimiento__lte=limite)
    elif estado == 'pagadas':
        qs = qs.filter(pagada)
    qs = qs.order_by('fecha_vencimiento', 'credito_id', 'numero')

    abiertas = base.exclude(pagada)
    contexto = {
        'titulo': 'Cuotas', 'seccion_activa': 'creditos', 'q': q, 'estado_filtro': estado,
        'filtros_estado': FILTROS_CUOTA, 'hoy': hoy,
        'cuotas': Paginator(qs, 25).get_page(request.GET.get('page')),
        'cant_vencidas': abiertas.filter(fecha_vencimiento__lt=hoy).count(),
        'cant_por_vencer': abiertas.filter(fecha_vencimiento__gte=hoy, fecha_vencimiento__lte=limite).count(),
        'cant_abiertas': abiertas.count(),
        'cant_pagadas': base.filter(pagada).count(),
    }
    return render(request, 'creditos/cuota_list.html', contexto)


# ======================================================================
# Pagos (historial de abonos y pagos de cuotas)
# ======================================================================

def _fecha_get(request, nombre):
    texto = request.GET.get(nombre, '').strip()
    try:
        return datetime.date.fromisoformat(texto) if texto else None
    except ValueError:
        return None


def _pagos_filtrados(request, empresa):
    qs = AbonoCredito.objects.filter(credito__empresa=empresa).select_related(
        'credito', 'credito__cliente', 'credito__venta', 'metodo_pago', 'registrado_por')
    q = request.GET.get('q', '').strip()
    if q:
        filtro = (Q(credito__cliente__nombre__icontains=q) | Q(credito__cliente__apellido__icontains=q)
                  | Q(credito__cliente__documento__icontains=q))
        filtro |= Q(credito__venta__documento_apertura__icontains=q)
        if q.isdigit():
            filtro |= Q(credito__venta__invoice_number=int(q)) | Q(credito__venta__pk=int(q))
        qs = qs.filter(filtro)
    desde, hasta = _fecha_get(request, 'desde'), _fecha_get(request, 'hasta')
    if desde:
        qs = qs.filter(fecha__date__gte=desde)
    if hasta:
        qs = qs.filter(fecha__date__lte=hasta)
    metodo = request.GET.get('metodo', '').strip()
    if metodo.isdigit():
        qs = qs.filter(metodo_pago_id=int(metodo))
    return qs.order_by('-fecha', '-id'), {'q': q, 'desde': desde, 'hasta': hasta, 'metodo': metodo}


@login_required
@role_required(*ROLES_CREDITOS)
@requiere_modulo('creditos')
def pago_list(request):
    empresa = obtener_empresa_actual(request)
    qs, filtros = _pagos_filtrados(request, empresa)
    if request.GET.get('formato') == 'excel':
        filas = [[
            a.fecha.strftime('%d/%m/%Y %H:%M'), a.credito.cliente.nombre_completo, a.credito.cliente.documento,
            a.credito.numero_factura_display, a.get_tipo_display() if a.valor > 0 else 'Reverso',
            a.metodo_pago.nombre, float(a.valor), float(a.saldo_posterior) if a.saldo_posterior is not None else '',
            a.registrado_por.username if a.registrado_por else '', a.observaciones,
        ] for a in qs]
        return exportar_a_excel('pagos_creditos', [
            'Fecha', 'Cliente', 'Documento', 'Factura', 'Tipo', 'Método', 'Valor', 'Saldo posterior', 'Registrado por',
            'Observaciones'], filas, 'Pagos')
    total = qs.aggregate(t=Sum('valor'))['t'] or Decimal('0')
    contexto = {
        'titulo': 'Pagos de créditos', 'seccion_activa': 'creditos', **filtros,
        'pagos': Paginator(qs, 25).get_page(request.GET.get('page')), 'total_pagos': total,
        'metodos': PaymentMethod.activos_de(empresa).exclude(codigo__in=services.FORMAS_FINANCIADAS),
        'querystring': request.GET.urlencode(),
    }
    return render(request, 'creditos/pago_list.html', contexto)


# ======================================================================
# Mora
# ======================================================================

@login_required
@role_required(*ROLES_CREDITOS)
@requiere_modulo('creditos')
def mora_list(request):
    """Créditos con cuotas vencidas (o, sin plan, con la fecha vencida):
    saldo vencido, días de atraso y mora causada (aún sin liquidar)."""
    empresa = obtener_empresa_actual(request)
    hoy = timezone.localdate()
    q = request.GET.get('q', '').strip()
    qs = (Credito.objects.filter(empresa=empresa, estado=Credito.Estado.ACTIVO, saldo_pendiente__gt=0,
                                 fecha_vencimiento__lt=hoy)
          .select_related('cliente', 'venta').prefetch_related('cuotas').order_by('fecha_vencimiento'))
    if q:
        filtro = (Q(cliente__nombre__icontains=q) | Q(cliente__apellido__icontains=q)
                  | Q(cliente__documento__icontains=q))
        filtro |= Q(venta__documento_apertura__icontains=q)
        if q.isdigit():
            filtro |= Q(venta__invoice_number=int(q)) | Q(venta__pk=int(q))
        qs = qs.filter(filtro)
    filas = []
    total_vencido = total_mora = Decimal('0')
    for c in qs:
        if c.tiene_plan:
            vencidas = [x for x in c.cuotas.all() if x.saldo > 0 and x.fecha_vencimiento < hoy]
            saldo_vencido = sum((x.saldo for x in vencidas), Decimal('0'))
            dias = max((x.dias_atraso for x in vencidas), default=0)
            mora = services.mora_pendiente(c)
            n_vencidas = len(vencidas)
        else:
            saldo_vencido, dias, mora, n_vencidas = c.saldo_pendiente, (hoy - c.fecha_vencimiento).days, Decimal('0'), 0
        total_vencido += saldo_vencido
        total_mora += mora
        filas.append({'credito': c, 'saldo_vencido': saldo_vencido, 'dias': dias, 'mora': mora, 'cuotas_vencidas': n_vencidas})
    contexto = {
        'titulo': 'Mora', 'seccion_activa': 'creditos', 'q': q, 'filas': filas,
        'total_vencido': total_vencido, 'total_mora': total_mora, 'cantidad': len(filas),
    }
    return render(request, 'creditos/mora_list.html', contexto)


@login_required
@role_required(*ROLES_CREDITOS)
@requiere_modulo('creditos')
@require_POST
def mora_liquidar(request):
    """Liquida (carga al saldo) la mora causada de todos los créditos de la empresa."""
    empresa = obtener_empresa_actual(request)
    afectados, total = services.liquidar_mora_empresa(empresa)
    if afectados:
        messages.success(request, f'Mora liquidada en {afectados} crédito(s) por un total de ${total:,.0f}.')
    else:
        messages.info(request, 'No hay mora pendiente por liquidar.')
    return redirect('creditos:mora_list')


# ======================================================================
# Historial de movimientos
# ======================================================================

@login_required
@role_required(*ROLES_CREDITOS)
@requiere_modulo('creditos')
def historial_list(request):
    """Feed de movimientos de la empresa: pagos, reversos, planes, mora y anulaciones."""
    empresa = obtener_empresa_actual(request)
    q = request.GET.get('q', '').strip()
    desde, hasta = _fecha_get(request, 'desde'), _fecha_get(request, 'hasta')
    abonos = AbonoCredito.objects.filter(credito__empresa=empresa).select_related(
        'credito', 'credito__cliente', 'credito__venta', 'metodo_pago', 'registrado_por')
    movs = MovimientoCredito.objects.filter(credito__empresa=empresa).select_related(
        'credito', 'credito__cliente', 'credito__venta', 'usuario')
    if q:
        filtro = lambda p: (Q(**{f'{p}cliente__nombre__icontains': q}) | Q(**{f'{p}cliente__apellido__icontains': q})
                            | Q(**{f'{p}cliente__documento__icontains': q}))
        fa, fm = filtro('credito__'), filtro('credito__')
        fa |= Q(credito__venta__documento_apertura__icontains=q)
        fm |= Q(credito__venta__documento_apertura__icontains=q)
        if q.isdigit():
            fa |= Q(credito__venta__invoice_number=int(q)) | Q(credito__venta__pk=int(q))
            fm |= Q(credito__venta__invoice_number=int(q)) | Q(credito__venta__pk=int(q))
        abonos, movs = abonos.filter(fa), movs.filter(fm)
    if desde:
        abonos, movs = abonos.filter(fecha__date__gte=desde), movs.filter(fecha__date__gte=desde)
    if hasta:
        abonos, movs = abonos.filter(fecha__date__lte=hasta), movs.filter(fecha__date__lte=hasta)
    tipo = request.GET.get('tipo', '')
    eventos = []
    if tipo in ('', 'pago', 'reverso'):
        for a in abonos.order_by('-fecha')[:300]:
            es_reverso = a.valor < 0
            if tipo == 'pago' and es_reverso or tipo == 'reverso' and not es_reverso:
                continue
            eventos.append({
                'fecha': a.fecha, 'credito': a.credito, 'tipo': 'reverso' if es_reverso else 'pago',
                'concepto': 'Reverso de pago' if es_reverso else a.get_tipo_display(),
                'detalle': a.metodo_pago.nombre + (f' · {a.observaciones}' if a.observaciones else ''),
                'valor': a.valor, 'saldo': a.saldo_posterior,
                'usuario': a.registrado_por.username if a.registrado_por else '',
            })
    if tipo in ('', 'plan', 'mora', 'creacion', 'anulacion'):
        for m in movs.order_by('-fecha')[:300]:
            if tipo and m.tipo != tipo:
                continue
            eventos.append({
                'fecha': m.fecha, 'credito': m.credito, 'tipo': m.tipo, 'concepto': m.get_tipo_display(),
                'detalle': m.detalle, 'valor': m.valor, 'saldo': m.saldo_posterior,
                'usuario': m.usuario.username if m.usuario else '',
            })
    eventos.sort(key=lambda e: e['fecha'], reverse=True)
    contexto = {
        'titulo': 'Historial de créditos', 'seccion_activa': 'creditos', 'q': q, 'desde': desde, 'hasta': hasta,
        'tipo_filtro': tipo, 'eventos': Paginator(eventos, 30).get_page(request.GET.get('page')),
        'tipos': [('', 'Todos'), ('pago', 'Pagos'), ('reverso', 'Reversos'), ('creacion', 'Registros'),
                  ('plan', 'Planes de cuotas'), ('mora', 'Mora liquidada'), ('anulacion', 'Anulaciones')],
        'querystring': request.GET.urlencode(),
    }
    return render(request, 'creditos/historial_list.html', contexto)


@login_required
@role_required(*ROLES_CREDITOS)
@requiere_modulo('creditos')
def credito_historial(request, pk):
    empresa = obtener_empresa_actual(request)
    credito = get_object_or_404(Credito.objects.select_related('cliente', 'venta'), pk=pk, empresa=empresa)
    contexto = {
        'titulo': 'Historial del crédito', 'seccion_activa': 'creditos', 'credito': credito,
        'eventos': services.historial_credito(credito),
    }
    return render(request, 'creditos/credito_historial.html', contexto)


# ======================================================================
# Reportes: cartera y estados de cuenta
# ======================================================================

def _dinero(valor):
    return f'$ {valor:,.0f}'.replace(',', '.')


@login_required
@role_required(*ROLES_CREDITOS)
@requiere_modulo('creditos')
def cartera_reporte(request):
    empresa = obtener_empresa_actual(request)
    datos = services.cartera(empresa)
    contexto = {
        'titulo': 'Reporte de cartera', 'seccion_activa': 'creditos', 'datos': datos,
        'buckets': services.BUCKETS, 'hoy': timezone.localdate(),
        'totales_lista': [(etiqueta, datos['totales'][k]) for k, etiqueta in services.BUCKETS],
    }
    return render(request, 'creditos/cartera.html', contexto)


def _filas_cartera(datos):
    filas = []
    for f in datos['filas']:
        c = f['credito']
        filas.append([c.cliente.nombre_completo, c.cliente.documento, c.numero_factura_display,
                      c.fecha_vencimiento.strftime('%d/%m/%Y') if c.fecha_vencimiento else '—']
                     + [f['edades'][k] for k, _ in services.BUCKETS] + [f['saldo'], f['mora']])
    return filas


@login_required
@role_required(*ROLES_CREDITOS)
@requiere_modulo('creditos')
def cartera_excel(request):
    empresa = obtener_empresa_actual(request)
    datos = services.cartera(empresa)
    encabezados = ['Cliente', 'Documento', 'Factura', 'Próx. vencimiento'] + [e for _, e in services.BUCKETS] + [
        'Saldo total', 'Mora causada']
    filas = [[float(v) if isinstance(v, Decimal) else v for v in fila] for fila in _filas_cartera(datos)]
    filas.append(['TOTAL', '', '', ''] + [float(datos['totales'][k]) for k, _ in services.BUCKETS]
                 + [float(datos['total']), float(datos['mora_total'])])
    return exportar_a_excel('cartera_creditos', encabezados, filas, 'Cartera')


@login_required
@role_required(*ROLES_CREDITOS)
@requiere_modulo('creditos')
def cartera_pdf(request):
    from reports.pdf import generar_pdf_reporte
    empresa = obtener_empresa_actual(request)
    datos = services.cartera(empresa)
    config = obtener_configuracion_empresa(empresa)
    columnas = ['Cliente', 'Factura', 'Vence'] + ['Corriente', '1-30', '31-60', '61-90', '+90'] + ['Saldo', 'Mora']
    filas = []
    for f in datos['filas']:
        c = f['credito']
        filas.append([c.cliente.nombre_completo[:26], c.numero_factura_display,
                      c.fecha_vencimiento.strftime('%d/%m/%Y') if c.fecha_vencimiento else '—']
                     + [_dinero(f['edades'][k]) for k, _ in services.BUCKETS] + [_dinero(f['saldo']), _dinero(f['mora'])])
    resumen = [['Total cartera por cobrar', _dinero(datos['total'])]] + [
        [f'  {e}', _dinero(datos['totales'][k])] for k, e in services.BUCKETS
    ] + [['Mora causada (sin liquidar)', _dinero(datos['mora_total'])]]
    return generar_pdf_reporte(
        'Reporte de cartera', config, columnas, filas, 'cartera_creditos',
        subtitulo=f'Corte al {timezone.localdate():%d/%m/%Y}', resumen=resumen,
        alinear_derecha=[3, 4, 5, 6, 7, 8, 9], apaisado=True,
    )


@login_required
@role_required(*ROLES_CREDITOS)
@requiere_modulo('creditos')
def estado_cuenta(request, pk):
    """Estado de cuenta de un crédito (imprimible desde el navegador)."""
    empresa = obtener_empresa_actual(request)
    credito = get_object_or_404(Credito.objects.select_related('cliente', 'venta'), pk=pk, empresa=empresa)
    contexto = {
        'titulo': 'Estado de cuenta', 'seccion_activa': 'creditos', 'credito': credito,
        'eventos': services.historial_credito(credito), 'config': obtener_configuracion_empresa(empresa),
        'hoy': timezone.localdate(),
    }
    if credito.tiene_plan:
        plan = services.resumen_plan(credito)
        contexto['plan'] = plan
        contexto['saldo_total_hoy'] = plan['saldo_total_hoy']
    else:
        contexto['saldo_total_hoy'] = credito.saldo_pendiente
    return render(request, 'creditos/estado_cuenta.html', contexto)


def _tabla_estado_cuenta(credito):
    cuotas = [[c.numero, c.fecha_vencimiento.strftime('%d/%m/%Y'), float(c.capital), float(c.interes),
               float(c.mora_cobrada), float(c.total_cuota), float(c.valor_pagado), float(c.saldo), c.estado_display]
              for c in credito.cuotas.all()]
    return cuotas


@login_required
@role_required(*ROLES_CREDITOS)
@requiere_modulo('creditos')
def estado_cuenta_excel(request, pk):
    empresa = obtener_empresa_actual(request)
    credito = get_object_or_404(Credito.objects.select_related('cliente', 'venta'), pk=pk, empresa=empresa)
    if credito.tiene_plan:
        return exportar_a_excel(
            f'estado_cuenta_{credito.venta.numero}',
            ['Cuota', 'Vence', 'Capital', 'Interés', 'Mora', 'Total cuota', 'Pagado', 'Saldo', 'Estado'],
            _tabla_estado_cuenta(credito), 'Cuotas')
    eventos = services.historial_credito(credito)
    return exportar_a_excel(
        f'estado_cuenta_{credito.venta.numero}',
        ['Fecha', 'Movimiento', 'Detalle', 'Cargo', 'Abono'],
        [[e['fecha'].strftime('%d/%m/%Y %H:%M'), e['concepto'], e['detalle'], float(e['cargo']), float(e['abono'])]
         for e in eventos], 'Movimientos')


@login_required
@role_required(*ROLES_CREDITOS)
@requiere_modulo('creditos')
def estado_cuenta_pdf(request, pk):
    from reports.pdf import generar_pdf_reporte
    empresa = obtener_empresa_actual(request)
    credito = get_object_or_404(Credito.objects.select_related('cliente', 'venta'), pk=pk, empresa=empresa)
    config = obtener_configuracion_empresa(empresa)
    resumen = [
        ['Cliente', credito.cliente.nombre_completo], ['Documento', credito.cliente.documento],
        ['Factura', credito.numero_factura_display], ['Valor de la venta', _dinero(credito.valor_total)],
        ['Abono inicial', _dinero(credito.abono_inicial)], ['Total abonado', _dinero(credito.total_abonado)],
        ['Saldo pendiente', _dinero(credito.saldo_pendiente)],
    ]
    if credito.tiene_plan:
        resumen.append(['Mora causada (sin liquidar)', _dinero(services.mora_pendiente(credito))])
        columnas = ['N.º', 'Vence', 'Capital', 'Interés', 'Mora', 'Total', 'Pagado', 'Saldo', 'Estado']
        filas = [[c.numero, c.fecha_vencimiento.strftime('%d/%m/%Y'), _dinero(c.capital), _dinero(c.interes),
                  _dinero(c.mora_cobrada), _dinero(c.total_cuota), _dinero(c.valor_pagado), _dinero(c.saldo),
                  c.estado_display] for c in credito.cuotas.all()]
        derecha = [2, 3, 4, 5, 6, 7]
    else:
        columnas = ['Fecha', 'Movimiento', 'Detalle', 'Cargo', 'Abono']
        filas = [[e['fecha'].strftime('%d/%m/%Y'), e['concepto'], e['detalle'][:50], _dinero(e['cargo']),
                  _dinero(e['abono'])] for e in services.historial_credito(credito)]
        derecha = [3, 4]
    return generar_pdf_reporte(
        'Estado de cuenta de crédito', config, columnas, filas, f'estado_cuenta_{credito.venta.numero}',
        subtitulo=f'Corte al {timezone.localdate():%d/%m/%Y}', resumen=resumen, alinear_derecha=derecha,
        apaisado=credito.tiene_plan,
    )


@login_required
@role_required(*ROLES_CREDITOS)
@requiere_modulo('creditos')
def estado_cuenta_cliente(request, cliente_id):
    """Estado de cuenta de TODOS los créditos de un cliente en la empresa."""
    empresa = obtener_empresa_actual(request)
    cliente = get_object_or_404(Client.objects.filter(creditos__empresa=empresa).distinct(), pk=cliente_id)
    contexto = {
        'titulo': 'Estado de cuenta del cliente', 'seccion_activa': 'creditos', 'cliente': cliente,
        'datos': services.estado_de_cuenta_cliente(empresa, cliente), 'config': obtener_configuracion_empresa(empresa),
        'hoy': timezone.localdate(),
    }
    return render(request, 'creditos/estado_cuenta_cliente.html', contexto)

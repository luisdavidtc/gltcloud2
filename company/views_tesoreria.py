"""
Pantalla de movimientos y saldo de un método de pago (Configuración →
Métodos de pago → Movimientos). Solo administradores. La lógica de saldos
vive en `company.tesoreria`.
"""

from datetime import date
from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from accounts.decorators import admin_required

from . import tesoreria
from .models import MovimientoMetodoPago, PaymentMethod
from cashregister.models import CashSession
from .tenant_utils import obtener_empresa_actual


def _fecha(valor):
    try:
        return date.fromisoformat(valor) if valor else None
    except ValueError:
        return None


def _metodo_de_la_empresa(request, pk):
    empresa = obtener_empresa_actual(request)
    return get_object_or_404(PaymentMethod, pk=pk, company__empresa=empresa)


@admin_required
def metodo_pago_movimientos(request, pk):
    """Movimientos del método ordenados por fecha, con el saldo que queda
    después de cada uno, el saldo al inicio del período y el saldo actual.
    Filtra por rango de fechas (`desde`, `hasta`)."""
    metodo = _metodo_de_la_empresa(request, pk)
    desde, hasta = _fecha(request.GET.get('desde')), _fecha(request.GET.get('hasta'))

    movimientos = MovimientoMetodoPago.objects.filter(metodo=metodo)
    if desde:
        movimientos = movimientos.filter(fecha__gte=desde)
    if hasta:
        movimientos = movimientos.filter(fecha__lte=hasta)

    saldo_inicial = tesoreria.saldo_hasta(metodo, desde) if desde else Decimal('0')
    corriente = saldo_inicial
    filas = []
    ingresos = egresos = Decimal('0')
    for mov in movimientos.order_by('fecha', 'id'):
        if mov.tipo == MovimientoMetodoPago.Tipo.INGRESO:
            corriente += mov.valor
            ingresos += mov.valor
        else:
            corriente -= mov.valor
            egresos += mov.valor
        filas.append({'mov': mov, 'saldo': corriente})
    filas.reverse()  # lo más reciente primero

    # Trazabilidad: sesión de caja de origen de cada cierre y compra asociada.
    sesiones = {
        s.pk: s for s in CashSession.objects.filter(
            empresa=metodo.company.empresa, pk__in={f['mov'].sesion_id for f in filas if f['mov'].sesion_id})
        .select_related('usuario')
    }
    for fila in filas:
        fila['sesion'] = sesiones.get(fila['mov'].sesion_id)
    es_caja_mayor = metodo.codigo == tesoreria.CODIGO_CAJA_MAYOR
    pendientes = tesoreria.cierres_pendientes(metodo.company.empresa) if es_caja_mayor else []

    return render(request, 'company/metodo_pago_movimientos.html', {
        'titulo': f'{metodo.nombre} · movimientos',
        'seccion_activa': 'configuracion_empresa',
        'metodo': metodo,
        'filas': filas,
        'saldo_actual': tesoreria.saldo(metodo),
        'saldo_inicial': saldo_inicial,
        'ingresos': ingresos,
        'egresos': egresos,
        'filtros': {'desde': request.GET.get('desde', ''), 'hasta': request.GET.get('hasta', '')},
        'hoy': timezone.localdate().isoformat(),
        'es_caja_mayor': es_caja_mayor,
        'cierres_pendientes': pendientes,
    })


@admin_required
@require_POST
def metodo_pago_movimiento_crear(request, pk):
    """Registra un ingreso, un egreso o el saldo inicial a mano."""
    metodo = _metodo_de_la_empresa(request, pk)
    volver = reverse('company:metodo_pago_movimientos', args=[metodo.pk])
    tipo = request.POST.get('tipo')
    if tipo not in dict(MovimientoMetodoPago.Tipo.choices):
        messages.error(request, 'Elige si es un ingreso o un egreso.')
        return redirect(volver)
    try:
        valor = Decimal((request.POST.get('valor') or '').replace(',', '.'))
    except InvalidOperation:
        messages.error(request, 'Escribe un valor numérico válido.')
        return redirect(volver)
    try:
        tesoreria.registrar(
            metodo, tipo, valor, request.POST.get('concepto', ''),
            fecha=_fecha(request.POST.get('fecha')), usuario=request.user,
        )
    except ValueError as e:
        messages.error(request, str(e))
    else:
        messages.success(request, 'Movimiento registrado.')
    return redirect(volver)


@admin_required
@require_POST
def metodo_pago_sincronizar_cierres(request, pk):
    """Traslada a CAJA MAYOR los cierres de caja que aún no se acreditaron
    (por ejemplo, los hechos antes de existir este libro). Idempotente."""
    metodo = _metodo_de_la_empresa(request, pk)
    if metodo.codigo != tesoreria.CODIGO_CAJA_MAYOR:
        messages.error(request, 'Esta acción solo aplica a CAJA MAYOR.')
    else:
        cantidad = tesoreria.sincronizar_cierres(metodo.company.empresa)
        if cantidad:
            messages.success(request, f'Se trasladaron a CAJA MAYOR {cantidad} cierre(s) de caja pendientes.')
        else:
            messages.info(request, 'No había cierres pendientes: CAJA MAYOR ya está al día.')
    return redirect('company:metodo_pago_movimientos', pk=metodo.pk)

"""Estados financieros y cartera en tiempo real.

* Balance general y estado de resultados: desde líneas de asientos contabilizados
  (clases PUC 1–7).
* Cuentas por cobrar / pagar: cartera operativa del ERP (clientes y compras)
  más saldos contables de referencia en cuentas de deudores/proveedores.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from django.db.models import Sum, Q, F, Count

from .models import (
    EstadoAsiento,
    LineaAsiento,
    NaturalezaCuenta,
)
from .services_libros import _parse_fecha, balance_prueba

CERO = Decimal('0')


def _saldos_por_clase(empresa, *, hasta: date, clases: tuple[str, ...]):
    """Agrega movimientos hasta `hasta` y calcula saldo por cuenta en esas clases."""
    qs = LineaAsiento.objects.filter(
        asiento__empresa=empresa,
        asiento__estado=EstadoAsiento.CONTABILIZADO,
        asiento__fecha__lte=hasta,
        cuenta__clase__in=clases,
        cuenta__activa=True,
    )
    rows = (
        qs.values(
            'cuenta_id', 'cuenta__codigo', 'cuenta__nombre',
            'cuenta__naturaleza', 'cuenta__clase', 'cuenta__acepta_movimiento',
        )
        .annotate(total_debito=Sum('debito'), total_credito=Sum('credito'))
        .order_by('cuenta__codigo')
    )
    resultado = []
    for r in rows:
        d = r['total_debito'] or CERO
        c = r['total_credito'] or CERO
        if r['cuenta__naturaleza'] == NaturalezaCuenta.DEBITO:
            saldo = d - c
        else:
            saldo = c - d
        if saldo == 0 and not r['cuenta__acepta_movimiento']:
            # omitir grupos sin saldo si no tienen movimiento neto
            if d == 0 and c == 0:
                continue
        if saldo == 0 and d == 0 and c == 0:
            continue
        resultado.append({
            'cuenta_id': r['cuenta_id'],
            'codigo': r['cuenta__codigo'],
            'nombre': r['cuenta__nombre'],
            'clase': r['cuenta__clase'],
            'naturaleza': r['cuenta__naturaleza'],
            'debito': d,
            'credito': c,
            'saldo': saldo,
            'saldo_abs': abs(saldo),
        })
    return resultado


def balance_general(empresa, *, hasta=None):
    """Estado de situación financiera a una fecha de corte."""
    hasta = hasta or date.today()
    activos = _saldos_por_clase(empresa, hasta=hasta, clases=('1',))
    pasivos = _saldos_por_clase(empresa, hasta=hasta, clases=('2',))
    patrimonio = _saldos_por_clase(empresa, hasta=hasta, clases=('3',))

    # Resultado del ejercicio (4-7) acumulado hasta la fecha → afecta patrimonio
    resultado_filas = _saldos_por_clase(empresa, hasta=hasta, clases=('4', '5', '6', '7'))
    # Ingresos (crédito nat) aumentan utilidad; gastos/costos (débito) la reducen
    utilidad = CERO
    for f in resultado_filas:
        if f['clase'] == '4':
            utilidad += f['saldo']  # naturaleza crédito: saldo positivo = ingreso
        else:
            utilidad -= f['saldo']  # naturaleza débito: saldo positivo = gasto

    total_activo = sum((f['saldo'] for f in activos), CERO)
    total_pasivo = sum((f['saldo'] for f in pasivos), CERO)
    total_patrimonio = sum((f['saldo'] for f in patrimonio), CERO) + utilidad
    total_pasivo_patrimonio = total_pasivo + total_patrimonio

    return {
        'hasta': hasta,
        'activos': activos,
        'pasivos': pasivos,
        'patrimonio': patrimonio,
        'utilidad_ejercicio': utilidad,
        'total_activo': total_activo,
        'total_pasivo': total_pasivo,
        'total_patrimonio': total_patrimonio,
        'total_pasivo_patrimonio': total_pasivo_patrimonio,
        'cuadrado': total_activo == total_pasivo_patrimonio,
        'diferencia': total_activo - total_pasivo_patrimonio,
    }


def estado_resultados(empresa, *, desde=None, hasta=None):
    """Estado de resultados del período (ingresos − costos − gastos)."""
    hasta = hasta or date.today()
    desde = desde or date(hasta.year, 1, 1)

    def _periodo(clases):
        qs = LineaAsiento.objects.filter(
            asiento__empresa=empresa,
            asiento__estado=EstadoAsiento.CONTABILIZADO,
            asiento__fecha__gte=desde,
            asiento__fecha__lte=hasta,
            cuenta__clase__in=clases,
            cuenta__activa=True,
        )
        rows = (
            qs.values('cuenta_id', 'cuenta__codigo', 'cuenta__nombre', 'cuenta__naturaleza', 'cuenta__clase')
            .annotate(total_debito=Sum('debito'), total_credito=Sum('credito'))
            .order_by('cuenta__codigo')
        )
        filas = []
        total = CERO
        for r in rows:
            d = r['total_debito'] or CERO
            c = r['total_credito'] or CERO
            if r['cuenta__naturaleza'] == NaturalezaCuenta.DEBITO:
                saldo = d - c
            else:
                saldo = c - d
            if saldo == 0 and d == 0 and c == 0:
                continue
            filas.append({
                'cuenta_id': r['cuenta_id'],
                'codigo': r['cuenta__codigo'],
                'nombre': r['cuenta__nombre'],
                'clase': r['cuenta__clase'],
                'saldo': saldo,
            })
            total += saldo
        return filas, total

    ingresos, total_ingresos = _periodo(('4',))
    gastos, total_gastos = _periodo(('5',))
    costos, total_costos = _periodo(('6', '7'))
    utilidad_bruta = total_ingresos - total_costos
    utilidad_operacional = utilidad_bruta - total_gastos
    utilidad_neta = utilidad_operacional

    return {
        'desde': desde,
        'hasta': hasta,
        'ingresos': ingresos,
        'costos': costos,
        'gastos': gastos,
        'total_ingresos': total_ingresos,
        'total_costos': total_costos,
        'total_gastos': total_gastos,
        'utilidad_bruta': utilidad_bruta,
        'utilidad_operacional': utilidad_operacional,
        'utilidad_neta': utilidad_neta,
    }


def cuentas_por_cobrar(empresa, *, q=''):
    """Cartera de clientes (ClienteEmpresa.saldo_utilizado) + total contable clase 13."""
    filas = []
    total = CERO
    try:
        from clients.models import ClienteEmpresa
        qs = (
            ClienteEmpresa.objects.filter(empresa=empresa, activo=True, saldo_utilizado__gt=0)
            .select_related('cliente')
            .order_by('-saldo_utilizado')
        )
        if q:
            qs = qs.filter(
                Q(cliente__nombre__icontains=q)
                | Q(cliente__apellido__icontains=q)
                | Q(cliente__documento__icontains=q)
            )
        for ce in qs[:500]:
            cli = ce.cliente
            nombre = f'{cli.nombre} {cli.apellido}'.strip() or cli.nombre
            doc = cli.documento or ''
            saldo = ce.saldo_utilizado or CERO
            total += saldo
            filas.append({
                'cliente_id': cli.pk,
                'nombre': nombre,
                'documento': doc,
                'limite': ce.limite_credito or CERO,
                'saldo': saldo,
                'disponible': (ce.limite_credito or CERO) - saldo,
            })
    except Exception:
        # App/tablas no disponibles: solo referencia contable
        pass

    contable = _saldos_por_clase(empresa, hasta=date.today(), clases=('1',))
    contable_cxc = [f for f in contable if f['codigo'].startswith('13')]
    total_contable = sum((f['saldo'] for f in contable_cxc), CERO)

    return {
        'filas': filas,
        'total_cartera': total,
        'cantidad': len(filas),
        'cuentas_contables': contable_cxc,
        'total_contable': total_contable,
    }



def cuentas_por_pagar(empresa, *, q='', estado=''):
    """Obligaciones a proveedores desde purchases.CuentaPorPagar + saldo contable 22."""
    filas = []
    total = CERO
    try:
        from purchases.models import CuentaPorPagar
        qs = (
            CuentaPorPagar.objects.filter(compra__empresa=empresa)
            .exclude(estado__in=(CuentaPorPagar.Estado.PAGADA, CuentaPorPagar.Estado.ANULADA))
            .select_related('compra', 'compra__proveedor')
            .order_by('fecha_vencimiento', '-id')
        )
        if estado:
            qs = qs.filter(estado=estado)
        if q:
            qs = qs.filter(
                Q(compra__numero_factura_proveedor__icontains=q)
                | Q(compra__proveedor__razon_social__icontains=q)
                | Q(compra__proveedor__nombre_comercial__icontains=q)
                | Q(compra__proveedor__nit__icontains=q)
            )
        for cxp in qs[:500]:
            prov = cxp.compra.proveedor
            nombre = prov.nombre_comercial or prov.razon_social
            saldo = cxp.saldo_pendiente or CERO
            total += saldo
            filas.append({
                'id': cxp.pk,
                'compra_id': cxp.compra_id,
                'numero_compra': cxp.compra.numero,
                'documento': cxp.compra.numero_factura_proveedor,
                'emision': cxp.compra.fecha,
                'proveedor': nombre,
                'nit': getattr(prov, 'nit', '') or '',
                'vencimiento': cxp.fecha_vencimiento,
                'valor_total': cxp.valor_total or CERO,
                'saldo': saldo,
                'estado': cxp.estado,
                'estado_display': cxp.get_estado_display(),
            })
    except Exception:
        pass

    contable = _saldos_por_clase(empresa, hasta=date.today(), clases=('2',))
    contable_cxp = [f for f in contable if f['codigo'].startswith('22') or f['codigo'].startswith('23')]
    total_contable = sum((f['saldo'] for f in contable_cxp), CERO)

    return {
        'filas': filas,
        'total_obligaciones': total,
        'cantidad': len(filas),
        'cuentas_contables': contable_cxp,
        'total_contable': total_contable,
    }



def resumen_estados(empresa) -> dict:
    hoy = date.today()
    bg = balance_general(empresa, hasta=hoy)
    er = estado_resultados(empresa, hasta=hoy)
    cxc = cuentas_por_cobrar(empresa)
    cxp = cuentas_por_pagar(empresa)
    return {
        'corte': hoy,
        'total_activo': bg['total_activo'],
        'utilidad_neta': er['utilidad_neta'],
        'total_cxc': cxc['total_cartera'],
        'total_cxp': cxp['total_obligaciones'],
    }

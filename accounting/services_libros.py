"""Libros contables en tiempo real a partir de asientos contabilizados.

No duplican información: leen `AsientoContable` / `LineaAsiento`.
Solo asientos en estado *contabilizado* afectan saldos y reportes.
"""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
from collections import OrderedDict

from django.db.models import Sum, Q, Count

from .models import (
    AsientoContable,
    CuentaContable,
    EstadoAsiento,
    LineaAsiento,
    NaturalezaCuenta,
)

CERO = Decimal('0')


def _parse_fecha(texto, default=None):
    if not texto:
        return default
    if isinstance(texto, date):
        return texto
    try:
        return date.fromisoformat(str(texto).strip()[:10])
    except ValueError:
        return default


def filtro_asientos_publicados(prefijo='asiento__'):
    # Una anulación contabilizada conserva el original y registra su reverso
    # en la fecha de anulación. Los borradores anulados nunca afectan libros.
    return (
        Q(**{prefijo + 'estado': EstadoAsiento.CONTABILIZADO})
        | Q(**{prefijo + 'estado': EstadoAsiento.ANULADO,
               prefijo + 'asiento_reverso__isnull': False})
    )


def _base_lineas(empresa, *, desde=None, hasta=None, cuenta_id=None):
    qs = LineaAsiento.objects.filter(
        filtro_asientos_publicados(),
        asiento__empresa=empresa,
    ).select_related('cuenta', 'asiento')
    if desde:
        qs = qs.filter(asiento__fecha__gte=desde)
    if hasta:
        qs = qs.filter(asiento__fecha__lte=hasta)
    if cuenta_id:
        qs = qs.filter(cuenta_id=cuenta_id)
    return qs


# ---------------------------------------------------------------------------
# Diario general
# ---------------------------------------------------------------------------

def diario_general(empresa, *, desde=None, hasta=None, q='', limit=500):
    """Movimientos en orden cronológico (líneas de asientos contabilizados)."""
    qs = _base_lineas(empresa, desde=desde, hasta=hasta).order_by(
        'asiento__fecha', 'asiento__numero', 'orden', 'id',
    )
    if q:
        qs = qs.filter(
            Q(asiento__concepto__icontains=q)
            | Q(asiento__numero_completo__icontains=q)
            | Q(cuenta__codigo__icontains=q)
            | Q(cuenta__nombre__icontains=q)
            | Q(descripcion__icontains=q)
        )
    total = qs.count()
    lineas = list(qs[:limit])
    tot_d = sum((l.debito for l in lineas), CERO)
    tot_c = sum((l.credito for l in lineas), CERO)
    return {
        'lineas': lineas,
        'total_registros': total,
        'mostrados': len(lineas),
        'total_debito': tot_d,
        'total_credito': tot_c,
        'cuadrado': tot_d == tot_c,
    }


# ---------------------------------------------------------------------------
# Libro mayor
# ---------------------------------------------------------------------------

def saldo_anterior_cuenta(empresa, cuenta, hasta_exclusive: date) -> tuple[Decimal, Decimal, Decimal]:
    """Suma débitos/créditos antes de `hasta_exclusive`. Devuelve (deb, cred, saldo)."""
    agg = LineaAsiento.objects.filter(
        filtro_asientos_publicados(),
        asiento__empresa=empresa,
        cuenta=cuenta,
        asiento__fecha__lt=hasta_exclusive,
    ).aggregate(d=Sum('debito'), c=Sum('credito'))
    d = agg['d'] or CERO
    c = agg['c'] or CERO
    if cuenta.naturaleza == NaturalezaCuenta.DEBITO:
        saldo = d - c
    else:
        saldo = c - d
    return d, c, saldo


def libro_mayor_cuenta(empresa, cuenta, *, desde=None, hasta=None):
    """Detalle de mayor de una cuenta con saldo de arrastre."""
    desde = desde or date(date.today().year, 1, 1)
    hasta = hasta or date.today()
    deb_ant, cred_ant, saldo_ant = saldo_anterior_cuenta(empresa, cuenta, desde)
    lineas = list(
        _base_lineas(empresa, desde=desde, hasta=hasta, cuenta_id=cuenta.pk)
        .order_by('asiento__fecha', 'asiento__numero', 'orden', 'id')
    )
    movimientos = []
    saldo = saldo_ant
    nat_debito = cuenta.naturaleza == NaturalezaCuenta.DEBITO
    for ln in lineas:
        if nat_debito:
            saldo = saldo + ln.debito - ln.credito
        else:
            saldo = saldo + ln.credito - ln.debito
        movimientos.append({
            'linea': ln,
            'asiento': ln.asiento,
            'debito': ln.debito,
            'credito': ln.credito,
            'saldo': saldo,
        })
    tot_d = sum((m['debito'] for m in movimientos), CERO)
    tot_c = sum((m['credito'] for m in movimientos), CERO)
    return {
        'cuenta': cuenta,
        'desde': desde,
        'hasta': hasta,
        'saldo_anterior': saldo_ant,
        'debito_anterior': deb_ant,
        'credito_anterior': cred_ant,
        'movimientos': movimientos,
        'total_debito': tot_d,
        'total_credito': tot_c,
        'saldo_final': saldo,
    }


def cuentas_con_movimiento(empresa, *, desde=None, hasta=None):
    """Cuentas que tienen al menos una línea contabilizada en el rango (o historial)."""
    filt = Q(
        filtro_asientos_publicados('lineas_asiento__asiento__'),
        lineas_asiento__asiento__empresa=empresa,
    )
    if desde:
        filt &= Q(lineas_asiento__asiento__fecha__gte=desde)
    if hasta:
        filt &= Q(lineas_asiento__asiento__fecha__lte=hasta)
    return (
        CuentaContable.objects.filter(empresa=empresa)
        .filter(filt)
        .distinct()
        .order_by('codigo')
    )


def resumen_mayor(empresa, *, desde=None, hasta=None):
    desde = desde or date(date.today().year, 1, 1)
    hasta = hasta or date.today()
    anterior = Q(asiento__fecha__lt=desde)
    periodo = Q(asiento__fecha__gte=desde)
    agrupado = _base_lineas(empresa, hasta=hasta).order_by('cuenta__codigo').values(
        'cuenta_id', 'cuenta__codigo', 'cuenta__nombre', 'cuenta__naturaleza',
    ).annotate(
        debe_anterior=Sum('debito', filter=anterior),
        haber_anterior=Sum('credito', filter=anterior),
        debito=Sum('debito', filter=periodo),
        credito=Sum('credito', filter=periodo),
    )
    cuentas = []
    for fila in agrupado:
        signo = 1 if fila['cuenta__naturaleza'] == NaturalezaCuenta.DEBITO else -1
        inicial = signo * ((fila['debe_anterior'] or CERO) - (fila['haber_anterior'] or CERO))
        debito, credito = fila['debito'] or CERO, fila['credito'] or CERO
        if inicial or debito or credito:
            cuentas.append({
                'pk': fila['cuenta_id'], 'codigo': fila['cuenta__codigo'], 'nombre': fila['cuenta__nombre'],
                'naturaleza': NaturalezaCuenta(fila['cuenta__naturaleza']).label,
                'inicial': inicial, 'debito': debito, 'credito': credito,
                'final': inicial + signo * (debito - credito),
            })
    return {'cuentas': cuentas, 'cantidad': len(cuentas)}



# ---------------------------------------------------------------------------
# Balance de prueba
# ---------------------------------------------------------------------------

def balance_prueba(empresa, *, desde=None, hasta=None, incluir_sin_movimiento=False):
    """Balance de prueba: totales débito/crédito y saldo por cuenta auxiliar.

    Si `desde` es None, toma todo el historial hasta `hasta` (o hoy).
    """
    hasta = hasta or date.today()
    qs = LineaAsiento.objects.filter(
        filtro_asientos_publicados(),
        asiento__empresa=empresa,
        asiento__fecha__lte=hasta,
    )
    if desde:
        qs = qs.filter(asiento__fecha__gte=desde)

    rows = (
        qs.values('cuenta_id', 'cuenta__codigo', 'cuenta__nombre', 'cuenta__naturaleza', 'cuenta__clase')
        .annotate(total_debito=Sum('debito'), total_credito=Sum('credito'))
        .order_by('cuenta__codigo')
    )

    detalle = []
    sum_d = CERO
    sum_c = CERO
    sum_sd = CERO
    sum_sc = CERO

    for r in rows:
        d = r['total_debito'] or CERO
        c = r['total_credito'] or CERO
        if r['cuenta__naturaleza'] == NaturalezaCuenta.DEBITO:
            saldo = d - c
            saldo_debito = saldo if saldo > 0 else CERO
            saldo_credito = -saldo if saldo < 0 else CERO
        else:
            saldo = c - d
            saldo_credito = saldo if saldo > 0 else CERO
            saldo_debito = -saldo if saldo < 0 else CERO
        sum_d += d
        sum_c += c
        sum_sd += saldo_debito
        sum_sc += saldo_credito
        detalle.append({
            'cuenta_id': r['cuenta_id'],
            'codigo': r['cuenta__codigo'],
            'nombre': r['cuenta__nombre'],
            'clase': r['cuenta__clase'],
            'naturaleza': r['cuenta__naturaleza'],
            'debito': d,
            'credito': c,
            'saldo_debito': saldo_debito,
            'saldo_credito': saldo_credito,
            'saldo': saldo,
        })

    return {
        'desde': desde,
        'hasta': hasta,
        'filas': detalle,
        'total_debito': sum_d,
        'total_credito': sum_c,
        'total_saldo_debito': sum_sd,
        'total_saldo_credito': sum_sc,
        'cuadrado_movimientos': sum_d == sum_c,
        'cuadrado_saldos': sum_sd == sum_sc,
        'cantidad_cuentas': len(detalle),
    }


def resumen_libros(empresa) -> dict:
    hoy = date.today()
    movimientos = LineaAsiento.objects.filter(
        filtro_asientos_publicados(),
        asiento__empresa=empresa,
    ).count()
    cuentas = (
        LineaAsiento.objects.filter(
            filtro_asientos_publicados(),
            asiento__empresa=empresa,
        )
        .values('cuenta_id')
        .distinct()
        .count()
    )
    return {
        'movimientos': movimientos,
        'cuentas_con_saldo': cuentas,
        'actualizado': hoy,
    }

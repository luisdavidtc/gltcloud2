"""Cálculo del plan de cuotas y la tabla de amortización de un crédito.

Módulo puro (sin Django ni base de datos): recibe números y fechas y
devuelve filas. Así se puede probar de forma aislada y lo reutilizan el
servicio de créditos, el POS y los reportes.

Convenciones:
- La tasa de interés es **% mensual** (efectiva) sobre saldo. Para otras
  periodicidades se prorratea: quincenal = tasa/2, semanal = tasa*7/30.
- Con tasa 0 las cuotas son iguales (sin interés). Con tasa > 0 se usa
  cuota fija (sistema francés).
- Todo se redondea a 2 decimales (ROUND_HALF_UP) y la **última cuota
  absorbe** la diferencia de redondeo: el capital siempre suma exactamente
  el monto financiado.
"""

import calendar
import datetime
from decimal import ROUND_HALF_UP, Decimal, getcontext

getcontext().prec = 28

CERO = Decimal('0')
DOS = Decimal('0.01')

PERIODICIDADES = (
    ('semanal', 'Semanal'),
    ('quincenal', 'Quincenal'),
    ('mensual', 'Mensual'),
)
CODIGOS_PERIODICIDAD = tuple(c for c, _ in PERIODICIDADES)
MAX_CUOTAS = 120
MAX_TASA = Decimal('100')


def redondear(valor):
    return Decimal(valor).quantize(DOS, rounding=ROUND_HALF_UP)


def sumar_meses(fecha, meses):
    """Suma meses calendario sin pasarse del último día del mes destino."""
    total = fecha.month - 1 + meses
    anio = fecha.year + total // 12
    mes = total % 12 + 1
    dia = min(fecha.day, calendar.monthrange(anio, mes)[1])
    return datetime.date(anio, mes, dia)


def fecha_cuota(primera, indice, periodicidad):
    """Fecha de la cuota `indice` (0 = la primera). Las mensuales se anclan
    siempre al día de la primera para que no se corran (31 ene -> 28 feb ->
    31 mar)."""
    if periodicidad == 'semanal':
        return primera + datetime.timedelta(days=7 * indice)
    if periodicidad == 'quincenal':
        return primera + datetime.timedelta(days=15 * indice)
    if periodicidad == 'mensual':
        return sumar_meses(primera, indice)
    raise ValueError('Periodicidad inválida.')


def tasa_del_periodo(tasa_mensual, periodicidad):
    """Tasa (fracción, no porcentaje) aplicable a cada periodo."""
    r = Decimal(str(tasa_mensual)) / Decimal('100')
    if periodicidad == 'mensual':
        return r
    if periodicidad == 'quincenal':
        return r / Decimal('2')
    if periodicidad == 'semanal':
        return r * Decimal('7') / Decimal('30')
    raise ValueError('Periodicidad inválida.')


def validar_condiciones(principal, numero_cuotas, periodicidad, tasa_mensual):
    if principal is None or Decimal(principal) <= 0:
        raise ValueError('El monto financiado debe ser mayor a cero.')
    if not isinstance(numero_cuotas, int) or numero_cuotas < 1:
        raise ValueError('El número de cuotas debe ser al menos 1.')
    if numero_cuotas > MAX_CUOTAS:
        raise ValueError(f'El número de cuotas no puede superar {MAX_CUOTAS}.')
    if periodicidad not in CODIGOS_PERIODICIDAD:
        raise ValueError('Selecciona una periodicidad válida (semanal, quincenal o mensual).')
    tasa = Decimal(str(tasa_mensual))
    if tasa < 0 or tasa > MAX_TASA:
        raise ValueError('La tasa de interés debe estar entre 0 y 100 % mensual.')


def generar_plan(principal, numero_cuotas, periodicidad, tasa_mensual, primera_fecha):
    """Devuelve la lista de cuotas: dicts con `numero`, `fecha`, `capital`,
    `interes`, `valor_cuota` y `saldo_capital` (capital que queda después de
    pagar esa cuota)."""
    principal = redondear(principal)
    validar_condiciones(principal, numero_cuotas, periodicidad, tasa_mensual)
    r = tasa_del_periodo(tasa_mensual, periodicidad)
    n = numero_cuotas

    if r > 0:
        cuota_fija = redondear(principal * r / (1 - (1 + r) ** (-n)))
    else:
        cuota_fija = redondear(principal / n)

    filas = []
    saldo = principal
    for i in range(n):
        interes = redondear(saldo * r)
        if i == n - 1:                      # la última cuota cierra exacto
            capital = saldo
        else:
            capital = redondear(cuota_fija - interes)
            if capital > saldo:
                capital = saldo
            if capital < CERO:
                capital = CERO
        saldo = redondear(saldo - capital)
        filas.append({
            'numero': i + 1,
            'fecha': fecha_cuota(primera_fecha, i, periodicidad),
            'capital': capital,
            'interes': interes,
            'valor_cuota': redondear(capital + interes),
            'saldo_capital': saldo,
        })
    return filas


def totales(filas):
    """(capital, interés, total) de un plan."""
    capital = sum((f['capital'] for f in filas), CERO)
    interes = sum((f['interes'] for f in filas), CERO)
    return capital, interes, capital + interes


def mora_de_cuota(base, tasa_mora_mensual, dias):
    """Mora simple: `base` x tasa mensual/30 x días de atraso."""
    if dias <= 0 or base <= 0 or Decimal(str(tasa_mora_mensual)) <= 0:
        return CERO
    diaria = Decimal(str(tasa_mora_mensual)) / Decimal('100') / Decimal('30')
    return redondear(Decimal(base) * diaria * dias)

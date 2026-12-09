"""
Saldos por método de pago (BANCO BANCOLOMBIA, ADDI, CAJA MAYOR…).

Cada método de pago de la empresa lleva un libro de movimientos
(`MovimientoMetodoPago`); su saldo es ingresos − egresos. Este módulo
concentra la lógica para que no se repita en las vistas:

- `asegurar_metodos_tesoreria`: crea (si faltan) los métodos que pidió
  el negocio para llevar saldo: BANCO BANCOLOMBIA, ADDI, BANCO BBVA y
  CAJA MAYOR. "CREDITOS" ya existe como el método de sistema `credito`.
- `registrar`: ingreso/egreso con validación de saldo para egresos.
- `acreditar_cierre`: al cerrar una caja, suma lo vendido por cada
  método (el efectivo neto del día entra a CAJA MAYOR). Se conecta a la
  señal `post_save` de `CashSession` (ver `company.apps`), de modo que
  funciona igual en el cierre manual y en el automático sin modificar
  ninguno de los dos.
- `egreso_por_compra`: descuenta una compra pagada con un método.
- `cierres_pendientes` / `sincronizar_cierres`: cierres que, por haberse
  hecho antes de existir este libro o por un fallo aislado, todavía no
  se han trasladado a CAJA MAYOR (acción manual, idempotente).
"""

import logging
from decimal import Decimal

from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from .models import Company, MovimientoMetodoPago, PaymentMethod

logger = logging.getLogger(__name__)

CODIGO_CAJA_MAYOR = 'caja-mayor'
CODIGO_BANCO_PRINCIPAL = 'banco-principal'

# (nombre, codigo, icono) — afecta_caja=False en todos: ninguno es el
# cajón físico del POS.
# Banco principal = capital de trabajo (compras de mercancía).
# Caja mayor = efectivo consolidado de ventas del día.
# Bancolombia / BBVA / etc. = dinero de ventas por transferencia.
METODOS_TESORERIA = [
    ('BANCO PRINCIPAL', CODIGO_BANCO_PRINCIPAL, '🏛️'),
    ('BANCO BANCOLOMBIA', 'banco-bancolombia', '🏦'),
    ('ADDI', 'addi', '🟣'),
    ('BANCO BBVA', 'banco-bbva', '🏦'),
    ('CAJA MAYOR', CODIGO_CAJA_MAYOR, '💰'),
]

# Clasificación para la UI de Bancos (Fase 1).
CLASIFICACION_CUENTA = {
    CODIGO_BANCO_PRINCIPAL: 'capital',
    CODIGO_CAJA_MAYOR: 'caja',
    'efectivo': 'caja',
}
# Cualquier otro método con código banco-* o el resto → 'banco'


def dinero(valor):
    """Formato $1.234.567 para mensajes."""
    return '$' + f'{Decimal(valor):,.0f}'.replace(',', '.')


def mensaje_saldo_insuficiente(metodo, disponible, requerido, *, operacion='esta operación'):
    """Mensaje unificado de saldo insuficiente (Fase 3).

    Incluye cifras claras y qué puede hacer el usuario (ingreso, traslado,
    otra cuenta). Usado por egresos de tesorería, traslados, gastos, compras
    y nómina.
    """
    faltante = Decimal(requerido) - Decimal(disponible)
    if faltante < 0:
        faltante = Decimal('0')
    return (
        f'Saldo insuficiente en «{metodo.nombre}» para {operacion}: '
        f'disponible {dinero(disponible)}, se necesitan {dinero(requerido)} '
        f'(faltan {dinero(faltante)}). '
        f'Opciones: (1) registrar un ingreso/saldo inicial en esa cuenta, '
        f'(2) hacer un traslado desde otra cuenta en Contabilidad → Bancos, '
        f'(3) pagar con otra cuenta que sí tenga fondos.'
    )


def asegurar_metodos_tesoreria(company):
    """Crea los métodos de tesorería que falten en `company`. Idempotente."""
    existentes = set(company.metodos_pago.values_list('codigo', flat=True))
    siguiente = company.metodos_pago.count()
    for nombre, codigo, icono in METODOS_TESORERIA:
        if codigo in existentes:
            continue
        PaymentMethod.objects.create(
            company=company, nombre=nombre, codigo=codigo, icono=icono,
            afecta_caja=False, orden=siguiente,
        )
        siguiente += 1


def saldo(metodo):
    """Saldo actual del método (ingresos − egresos)."""
    return saldo_hasta(metodo, None)


def saldo_hasta(metodo, fecha_exclusiva):
    """Saldo del método con los movimientos ANTERIORES a `fecha_exclusiva`
    (todos si es None)."""
    qs = MovimientoMetodoPago.objects.filter(metodo=metodo)
    if fecha_exclusiva is not None:
        qs = qs.filter(fecha__lt=fecha_exclusiva)
    t = MovimientoMetodoPago.Tipo
    ingresos = qs.filter(tipo=t.INGRESO).aggregate(s=Sum('valor'))['s'] or Decimal('0')
    egresos = qs.filter(tipo=t.EGRESO).aggregate(s=Sum('valor'))['s'] or Decimal('0')
    return ingresos - egresos


def registrar(metodo, tipo, valor, concepto, *, origen=MovimientoMetodoPago.Origen.MANUAL,
              fecha=None, usuario=None, sesion_id=None, compra_id=None):
    """Registra un movimiento. Un egreso nunca deja el saldo en negativo:
    se bloquea la fila del método para que dos egresos simultáneos no
    gasten el mismo dinero. Lanza `ValueError` si el valor no es positivo
    o el saldo no alcanza."""
    if metodo.es_convenio:
        raise ValueError('Registra el recaudo del convenio en la cuenta bancaria que recibió la transferencia.')
    valor = Decimal(valor)
    if valor <= 0:
        raise ValueError('El valor del movimiento debe ser mayor que cero.')
    concepto = (concepto or '').strip()
    if not concepto:
        raise ValueError('Indica el concepto del movimiento.')
    with transaction.atomic():
        PaymentMethod.objects.select_for_update().get(pk=metodo.pk)
        if tipo == MovimientoMetodoPago.Tipo.EGRESO:
            disponible = saldo(metodo)
            if valor > disponible:
                raise ValueError(
                    mensaje_saldo_insuficiente(metodo, disponible, valor, operacion='el egreso')
                )
        return MovimientoMetodoPago.objects.create(
            metodo=metodo, fecha=fecha or timezone.localdate(), tipo=tipo, valor=valor,
            concepto=concepto[:200], origen=origen, usuario=usuario,
            sesion_id=sesion_id, compra_id=compra_id,
        )


def egreso_por_compra(compra, usuario=None):
    """Descuenta el total de la compra del saldo del método con que se pagó."""
    return registrar(
        compra.metodo_pago, MovimientoMetodoPago.Tipo.EGRESO, compra.total,
        f'Compra {compra.numero} · {compra.proveedor}',
        origen=MovimientoMetodoPago.Origen.COMPRA, usuario=usuario, compra_id=compra.pk,
    )


def acreditar_cierre(sesion):
    """Acredita en los saldos lo vendido durante una sesión de caja ya
    cerrada: cada método recibe lo vendido con él y CAJA MAYOR recibe el
    efectivo neto del día (saldo final − saldo inicial, o sea ventas en
    efectivo más ingresos menos gastos y retiros; la base con que se abrió
    la caja no se cuenta para no sumarla dos veces). Idempotente: una
    sesión acredita cada método una sola vez."""
    from cashregister.services import calcular_ventas_por_metodo

    company = Company.para_empresa(sesion.empresa)
    caja_mayor = company.metodos_pago.filter(codigo=CODIGO_CAJA_MAYOR, activo=True).first()
    metodos = {m.pk: m for m in company.metodos_pago.all()}
    fecha = sesion.business_date or timezone.localdate()
    origen = MovimientoMetodoPago.Origen.CIERRE_CAJA
    ingreso = MovimientoMetodoPago.Tipo.INGRESO

    def acreditar(metodo, valor, concepto):
        if valor <= 0 or MovimientoMetodoPago.objects.filter(
            origen=origen, sesion_id=sesion.pk, metodo=metodo,
        ).exists():
            return
        MovimientoMetodoPago.objects.create(
            metodo=metodo, fecha=fecha, tipo=ingreso, valor=valor, concepto=concepto,
            origen=origen, sesion_id=sesion.pk,
        )

    filas, _ = calcular_ventas_por_metodo(sesion)
    for fila in filas:
        metodo = metodos.get(fila['metodo_pago'])
        if metodo is None or fila['es_convenio'] or metodo.afecta_caja or metodo.codigo == CODIGO_CAJA_MAYOR:
            continue  # el efectivo se acredita aparte, como neto, en CAJA MAYOR
        acreditar(metodo, fila['total'], f'Ventas del cierre {sesion.numero} ({fila["cantidad"]} ventas)')

    if caja_mayor is None:
        return

    # Efectivo neto = saldo final − base de apertura. Como el saldo final ya
    # restó los gastos, retiros y devoluciones en efectivo de la sesión,
    # CAJA MAYOR recibe solo el efectivo que de verdad quedó. Las ventas con
    # tarjeta, transferencia, etc. nunca pasan por el cajón: no entran aquí.
    efectivo_neto = (sesion.saldo_final or Decimal('0')) - (sesion.saldo_inicial or Decimal('0'))
    if efectivo_neto > 0:
        acreditar(caja_mayor, efectivo_neto, f'Efectivo del cierre {sesion.numero}')
    elif efectivo_neto < 0:
        # Salió más efectivo (gastos, retiros) del que entró: CAJA MAYOR lo
        # asume. Se crea directamente (no con `registrar`) para que un saldo
        # insuficiente jamás impida cerrar la caja; el libro lo muestra.
        if not MovimientoMetodoPago.objects.filter(origen=origen, sesion_id=sesion.pk, metodo=caja_mayor).exists():
            MovimientoMetodoPago.objects.create(
                metodo=caja_mayor, fecha=fecha, tipo=MovimientoMetodoPago.Tipo.EGRESO, valor=-efectivo_neto,
                concepto=f'Gastos y retiros en efectivo del cierre {sesion.numero} (superan lo recibido)',
                origen=origen, sesion_id=sesion.pk,
            )


def acreditar_cierre_al_guardar(sender, instance, **kwargs):
    """Receptor de `post_save` de `CashSession`. Nunca debe romper el
    cierre de caja: cualquier error se registra en el log y se aísla en
    un savepoint para no invalidar la transacción del cierre."""
    if instance.estado != 'cerrada':
        return
    try:
        with transaction.atomic():
            acreditar_cierre(instance)
    except Exception:  # noqa: BLE001 — el cierre de caja tiene prioridad
        logger.exception('No se pudieron acreditar los saldos del cierre %s', instance.pk)


def cierres_pendientes(empresa):
    """Sesiones cerradas de la empresa con efectivo neto distinto de cero que
    aún no tienen su movimiento en CAJA MAYOR."""
    from cashregister.models import CashSession

    company = Company.para_empresa(empresa)
    caja_mayor = company.metodos_pago.filter(codigo=CODIGO_CAJA_MAYOR, activo=True).first()
    if caja_mayor is None:
        return []
    ya = set(MovimientoMetodoPago.objects.filter(
        metodo=caja_mayor, origen=MovimientoMetodoPago.Origen.CIERRE_CAJA, sesion_id__isnull=False,
    ).values_list('sesion_id', flat=True))
    pendientes = []
    for sesion in CashSession.objects.filter(empresa=empresa, estado='cerrada').order_by('fecha_apertura'):
        neto = (sesion.saldo_final or Decimal('0')) - (sesion.saldo_inicial or Decimal('0'))
        if neto != 0 and sesion.pk not in ya:
            pendientes.append(sesion)
    return pendientes


def sincronizar_cierres(empresa):
    """Revisa TODOS los cierres de la empresa y traslada lo que falte a CAJA
    MAYOR y a los demás métodos (ventas con banco, ADDI, etc.). Idempotente:
    un cierre ya acreditado no se vuelve a acreditar. Devuelve la cantidad de
    sesiones a las que se les creó algún movimiento."""
    from cashregister.models import CashSession

    cantidad = 0
    for sesion in CashSession.objects.filter(empresa=empresa, estado='cerrada').order_by('fecha_apertura'):
        antes = MovimientoMetodoPago.objects.filter(
            origen=MovimientoMetodoPago.Origen.CIERRE_CAJA, sesion_id=sesion.pk).count()
        with transaction.atomic():
            acreditar_cierre(sesion)
        despues = MovimientoMetodoPago.objects.filter(
            origen=MovimientoMetodoPago.Origen.CIERRE_CAJA, sesion_id=sesion.pk).count()
        if despues > antes:
            cantidad += 1
    return cantidad


def clasificacion_cuenta(metodo):
    """Clasifica una cuenta para la UI de Bancos: capital | caja | banco."""
    codigo = (metodo.codigo or '').lower()
    if codigo in CLASIFICACION_CUENTA:
        return CLASIFICACION_CUENTA[codigo]
    if metodo.afecta_caja:
        return 'caja'
    return 'banco'


def etiqueta_clasificacion(clave):
    return {
        'capital': 'Banco principal / capital de trabajo',
        'caja': 'Caja (efectivo)',
        'banco': 'Bancos y transferencias',
    }.get(clave, 'Otras cuentas')


def cuentas_tesoreria(empresa):
    """Lista de cuentas con saldo para la pantalla Bancos (Fase 1).

    Incluye los métodos de tesorería (Bancolombia, Caja mayor, Banco
    principal…) y el resto de métodos activos excepto crédito y cuentas
    internas de saldo a favor. No crea libros nuevos: reutiliza
    PaymentMethod + MovimientoMetodoPago.
    """
    company = Company.para_empresa(empresa)
    excluir = {'credito', 'saldo-favor', 'saldo_favor', 'plan-separe', 'plan_separe'}
    metodos = (
        company.metodos_pago.filter(activo=True, tercero_convenio__isnull=True)
        .exclude(codigo__in=excluir)
        .order_by('orden', 'nombre')
    )
    filas = []
    total = Decimal('0')
    for m in metodos:
        s = saldo(m)
        total += s
        filas.append({
            'metodo': m,
            'saldo': s,
            'clasificacion': clasificacion_cuenta(m),
            'etiqueta': etiqueta_clasificacion(clasificacion_cuenta(m)),
        })
    # Orden preferido: capital, caja, banco
    orden = {'capital': 0, 'caja': 1, 'banco': 2}
    filas.sort(key=lambda f: (orden.get(f['clasificacion'], 9), f['metodo'].orden, f['metodo'].nombre))
    return filas, total



def trasladar(metodo_origen, metodo_destino, valor, concepto='', *, fecha=None, usuario=None):
    """Traslado entre dos cuentas de tesorería (Fase 2).

    Genera un egreso en el origen y un ingreso en el destino en la misma
    transacción. Valida saldo suficiente en origen. No mueve efectivo de
    caja POS abierta: solo libros de PaymentMethod (incl. Caja mayor).

    Devuelve (movimiento_egreso, movimiento_ingreso).
    """
    valor = Decimal(valor)
    if valor <= 0:
        raise ValueError('El valor del traslado debe ser mayor que cero.')
    if metodo_origen.pk == metodo_destino.pk:
        raise ValueError('La cuenta de origen y la de destino deben ser distintas.')
    if metodo_origen.company_id != metodo_destino.company_id:
        raise ValueError('Las cuentas deben pertenecer a la misma empresa.')

    concepto = (concepto or '').strip() or f'Traslado {metodo_origen.nombre} → {metodo_destino.nombre}'
    fecha = fecha or timezone.localdate()

    with transaction.atomic():
        # Bloquear ambas filas en orden de pk para evitar deadlock
        ids = sorted([metodo_origen.pk, metodo_destino.pk])
        bloqueados = {
            m.pk: m
            for m in PaymentMethod.objects.select_for_update().filter(pk__in=ids)
        }
        origen = bloqueados[metodo_origen.pk]
        destino = bloqueados[metodo_destino.pk]

        disponible = saldo(origen)
        if valor > disponible:
            raise ValueError(
                mensaje_saldo_insuficiente(
                    origen, disponible, valor,
                    operacion=f'el traslado a «{destino.nombre}»',
                )
            )

        egreso = MovimientoMetodoPago.objects.create(
            metodo=origen,
            fecha=fecha,
            tipo=MovimientoMetodoPago.Tipo.EGRESO,
            valor=valor,
            concepto=f'Traslado a {destino.nombre}: {concepto}'[:200],
            origen=MovimientoMetodoPago.Origen.TRASLADO
            if hasattr(MovimientoMetodoPago.Origen, 'TRASLADO')
            else MovimientoMetodoPago.Origen.MANUAL,
            usuario=usuario,
        )
        ingreso = MovimientoMetodoPago.objects.create(
            metodo=destino,
            fecha=fecha,
            tipo=MovimientoMetodoPago.Tipo.INGRESO,
            valor=valor,
            concepto=f'Traslado desde {origen.nombre}: {concepto}'[:200],
            origen=MovimientoMetodoPago.Origen.TRASLADO
            if hasattr(MovimientoMetodoPago.Origen, 'TRASLADO')
            else MovimientoMetodoPago.Origen.MANUAL,
            usuario=usuario,
        )
        return egreso, ingreso

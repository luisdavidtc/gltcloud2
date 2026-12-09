"""Cambio de forma de pago de una venta ya registrada.

Reglas (todas dentro de UNA transacción; si algo falla no queda nada a medias):
* Solo ventas COMPLETADAS, de contado (las de crédito se gestionan con abonos en
  Créditos) y mientras la caja donde se hizo la venta siga abierta: el cierre de
  caja acredita a tesorería lo vendido por método, así que una caja ya cerrada no
  se toca (esos casos se corrigen con nota crédito/débito).
* El total NO cambia: los nuevos pagos deben sumar exactamente el total de la venta.
* El efectivo es lo único que mueve el saldo de la caja: la diferencia se registra
  como un movimiento nuevo (ingreso o ajuste negativo) ligado a la venta; los
  movimientos de caja ya existentes NUNCA se editan ni se borran.
* Los pagos anteriores y los nuevos quedan en el historial inmutable de la venta
  con usuario, fecha y motivo.
"""

from decimal import Decimal

from django.db import transaction

from cashregister import services as caja
from cashregister.models import CashMovement
from cashregister.daily import sesion_vigente

from . import historial
from .models import Sale, SalePayment

MAXIMO_PAGOS = 3
CODIGO_CREDITO = 'credito'
CODIGO_EFECTIVO = 'efectivo'


def _suma(lineas, codigo):
    return sum((v for m, v in lineas if m.codigo == codigo), Decimal('0'))


@transaction.atomic
def cambiar_forma_pago(venta, usuario, lineas, motivo):
    """`lineas`: lista de (PaymentMethod, valor). Devuelve el HistorialVenta creado.
    Lanza ValueError con un mensaje claro si la operación no es válida."""
    venta = Sale.objects.select_for_update().select_related('empresa', 'sesion_caja', 'vendedor').get(pk=venta.pk)
    motivo = (motivo or '').strip()
    if len(motivo) < 5:
        raise ValueError('Indica el motivo del cambio (mínimo 5 caracteres).')
    if venta.estado != Sale.Estado.COMPLETADA:
        raise ValueError('Solo se puede cambiar la forma de pago de una venta completada.')
    if getattr(venta, 'credito', None) is not None:
        raise ValueError('Las ventas a crédito no cambian de forma de pago: sus pagos se registran como abonos en Créditos.')
    if not lineas or len(lineas) > MAXIMO_PAGOS:
        raise ValueError(f'Indica entre 1 y {MAXIMO_PAGOS} formas de pago.')
    if len({m.pk for m, _ in lineas}) != len(lineas):
        raise ValueError('No repitas el mismo método de pago.')
    for metodo, valor in lineas:
        if metodo.company.empresa_id != venta.empresa_id or not metodo.activo:
            raise ValueError('Método de pago inválido o inactivo.')
        if metodo.codigo == CODIGO_CREDITO:
            raise ValueError('Para vender a crédito usa una venta a crédito; aquí no se admite el método Crédito.')
        if valor <= 0:
            raise ValueError('Cada método de pago debe tener un valor mayor a cero.')
    if sum((v for _, v in lineas), Decimal('0')) != venta.total:
        raise ValueError(f'Los pagos deben sumar exactamente el total de la venta (${venta.total}).')
    anteriores = list(venta.pagos.select_related('metodo_pago'))
    if any(p.tercero_convenio_id for p in anteriores) or any(m.es_convenio for m, _ in lineas):
        raise ValueError('Los pagos de convenios requieren revisión contable y conservan su autorización original.')
    if any(p.metodo_pago.codigo == CODIGO_CREDITO for p in anteriores):
        raise ValueError('Esta venta tiene una porción a crédito; ese saldo no se cambia desde aquí.')

    sesion = venta.sesion_caja
    if sesion is not None:
        caja.expirar_sesiones(venta.empresa)
        sesion.refresh_from_db()
    if sesion is None or not sesion_vigente(sesion):
        raise ValueError('Solo se puede cambiar la forma de pago mientras la caja de la venta siga abierta. '
                         'Para ventas de cajas ya cerradas usa una nota crédito/débito o una devolución.')

    antes = historial.estado_actual(venta)
    efectivo_antes = sum((p.valor for p in anteriores if p.metodo_pago.codigo == CODIGO_EFECTIVO), Decimal('0'))
    efectivo_despues = _suma(lineas, CODIGO_EFECTIVO)

    venta.pagos.all().delete()
    nuevos = [SalePayment.objects.create(venta=venta, metodo_pago=m, valor=v) for m, v in lineas]
    venta.metodo_pago = nuevos[0].metodo_pago.codigo if len(nuevos) == 1 else Sale.MetodoPago.MIXTO
    venta.save(update_fields=['metodo_pago'])

    delta = efectivo_despues - efectivo_antes
    if delta != 0:
        CashMovement.objects.create(
            sesion=sesion, usuario=sesion.usuario,
            tipo=CashMovement.Tipo.INGRESO if delta > 0 else CashMovement.Tipo.AJUSTE_NEGATIVO,
            concepto=f'Cambio forma de pago {venta.numero}',
            descripcion=f'Cambio de forma de pago de la venta {venta.numero}: efectivo '
                        f'{efectivo_antes} → {efectivo_despues}. Motivo: {motivo}',
            valor=abs(delta), origen=CashMovement.Origen.VENTA, venta_relacionada=venta)

    despues = historial.estado_actual(venta)
    despues['efectivo_en_caja'] = efectivo_despues
    antes['efectivo_en_caja'] = efectivo_antes
    return historial.registrar(venta, 'cambio_pago', usuario, motivo=motivo, anterior=antes, nuevo=despues,
                               referencia=venta.numero)

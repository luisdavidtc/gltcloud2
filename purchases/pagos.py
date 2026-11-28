"""Pagos y reversas de obligaciones a proveedores."""

from decimal import Decimal

from django.db import transaction

from cashregister.daily import fecha_operacion, validar_sesion_actual
from cashregister.models import CashMovement
from cashregister.services import caja_abierta_de, calcular_resumen_movimientos
from company import tesoreria
from company.models import MovimientoMetodoPago, PaymentMethod
from .models import AbonoCuentaPorPagar, Compra, CuentaPorPagar
from .contabilizacion import contabilizar_abono

CENTAVO = Decimal('0.01')
NO_PAGO = {'credito', 'plan_separe', 'plan-separe', 'saldo-favor', 'saldo_favor'}


def metodos(empresa, usuario):
    opciones = PaymentMethod.objects.filter(company__empresa=empresa, activo=True).exclude(codigo__in=NO_PAGO)
    if usuario.rol_en(empresa) != 'admin':
        opciones = opciones.exclude(codigo=tesoreria.CODIGO_CAJA_MAYOR)
    return opciones.order_by('orden', 'nombre')


def _movimientos(abono, empresa, *, reverso):
    metodo, usuario = abono.metodo, abono.usuario
    compra = abono.cuenta.compra
    detalle = f'{"Reversa de abono" if reverso else "Abono a proveedor"} · {compra.numero}'
    fecha = fecha_operacion(empresa)
    if metodo.afecta_caja or metodo.codigo == 'efectivo':
        sesion = validar_sesion_actual(
            caja_abierta_de(usuario, empresa), usuario, empresa, roles=('admin', 'vendedor', 'compras'),
        )
        if not reverso and abono.valor > calcular_resumen_movimientos(sesion)[0]['saldo_actual']:
            raise ValueError('La caja abierta no tiene suficiente efectivo para el abono.')
        abono.movimiento_caja = CashMovement.objects.create(
            sesion=sesion, usuario=usuario, origen=CashMovement.Origen.COMPRA, concepto=detalle,
            valor=abono.valor, tipo=CashMovement.Tipo.INGRESO if reverso else CashMovement.Tipo.EGRESO,
        )
    else:
        abono.movimiento_tesoreria = tesoreria.registrar(
            metodo, MovimientoMetodoPago.Tipo.INGRESO if reverso else MovimientoMetodoPago.Tipo.EGRESO,
            abono.valor, detalle, fecha=fecha, usuario=usuario, origen=MovimientoMetodoPago.Origen.COMPRA,
            compra_id=compra.pk,
        )
    abono.save(update_fields=['movimiento_caja', 'movimiento_tesoreria'])
    contabilizar_abono(abono, fecha, detalle)


@transaction.atomic
def registrar(empresa, usuario, compra_id, *, valor, metodo, referencia, nota='', reversa_id=None):
    if not usuario.is_active or (not usuario.is_superuser and not usuario.empresas_accesibles.filter(pk=empresa.pk).exists()):
        raise ValueError('No tienes acceso a esta empresa.')
    compra = Compra.objects.select_for_update().filter(
        pk=compra_id, empresa=empresa, estado=Compra.Estado.CONFIRMADA, forma_pago=Compra.FormaPago.CREDITO,
    ).first()
    if compra is None:
        raise ValueError('La compra a crédito no está disponible.')
    cuenta = CuentaPorPagar.objects.select_for_update().filter(compra=compra).first()
    if cuenta is None:
        raise ValueError('Esta compra no tiene una cuenta por pagar.')
    previo = cuenta.abonos.filter(referencia=referencia).first()
    if previo:
        if previo.usuario_id != usuario.pk or previo.reversa_de_id != reversa_id:
            raise ValueError('La referencia del movimiento ya fue utilizada.')
        return previo, False

    original = None
    if reversa_id is not None:
        if usuario.rol_en(empresa) != 'admin':
            raise ValueError('Solo el administrador puede anular abonos.')
        original = cuenta.abonos.select_related('metodo').filter(pk=reversa_id, reversa_de__isnull=True).first()
        if original is None or AbonoCuentaPorPagar.objects.filter(reversa_de=original).exists():
            raise ValueError('El abono no está disponible para anular.')
        if len(nota.strip()) < 5:
            raise ValueError('Indica el motivo de la anulación.')
        valor, metodo = original.valor, original.metodo
        saldo = cuenta.saldo_pendiente + valor
    else:
        if not metodos(empresa, usuario).filter(pk=getattr(metodo, 'pk', None)).exists():
            raise ValueError('Selecciona un método de pago autorizado para esta empresa.')
        if valor is None or not valor.is_finite() or valor <= 0 or valor != valor.quantize(CENTAVO):
            raise ValueError('Indica un importe positivo con hasta dos decimales.')
        if valor > cuenta.saldo_pendiente:
            raise ValueError('El abono supera el saldo pendiente.')
        saldo = cuenta.saldo_pendiente - valor
    abono = cuenta.abonos.create(
        valor=valor, metodo=metodo, usuario=usuario, nota=nota.strip()[:200],
        referencia=referencia, reversa_de=original,
    )
    _movimientos(abono, empresa, reverso=original is not None)
    if saldo == 0:
        estado = CuentaPorPagar.Estado.PAGADA
    elif saldo == cuenta.valor_total:
        estado = CuentaPorPagar.Estado.PENDIENTE
    else:
        estado = CuentaPorPagar.Estado.PARCIAL
    cuenta.saldo_pendiente, cuenta.estado = saldo, estado
    cuenta.save(update_fields=['saldo_pendiente', 'estado'])
    compra.estado_pago = estado
    compra.save(update_fields=['estado_pago'])
    return abono, True

"""Notas crédito (devoluciones / rebajas) y notas débito (cargos adicionales).

Cada operación ocurre en UNA transacción y deja todo consistente:

NOTA CRÉDITO
* Inventario: las unidades devueltas regresan al stock de la empresa con un
  movimiento `nota_credito` (aparece en el Kardex como devolución).
* Dinero: si la venta fue de contado se devuelve al cliente por el método elegido
  (efectivo → egreso de la caja abierta de quien hace la nota; otros métodos →
  egreso de tesorería). Si la venta es a crédito, primero se descuenta del saldo
  pendiente (Créditos Activos + cupo del cliente) y solo el excedente, si el
  cliente ya había pagado, se reembolsa.
* Límites: no se puede devolver más de lo vendido (descontando notas previas).

NOTA DÉBITO
* Cobra un valor adicional: en ventas a crédito se suma al saldo pendiente; en
  ventas de contado se cobra ya por el método elegido.

La factura original NUNCA se modifica; la nota y su historial son de solo inserción.
Un `token` evita duplicados por doble clic (misma nota si se reenvía el formulario).
"""

from decimal import Decimal

from inventory.cantidades import cantidad_decimal

from django.db import transaction
from django.db.models import Max, Sum

from cashregister import services as caja
from cashregister.models import CashMovement
from company import tesoreria
from creditos import services as creditos
from inventory import services as inventario
from tenants.models import Empresa

from . import garantias, historial
from .models import NotaVenta, NotaVentaItem, Sale

CENTAVO = Decimal('0.01')
CERO = Decimal('0')
FORMAS_NO_REEMBOLSO = creditos.FORMAS_FINANCIADAS


def _siguiente_consecutivo(empresa, tipo):
    Empresa.objects.select_for_update().get(pk=empresa.pk)          # serializa la numeración por empresa
    return (NotaVenta.objects.filter(empresa=empresa, tipo=tipo).aggregate(m=Max('consecutivo'))['m'] or 0) + 1


def _devuelto(item):
    return item.devoluciones.filter(nota__tipo=NotaVenta.Tipo.CREDITO).aggregate(s=Sum('cantidad'))['s'] or 0


def pendientes_de_devolver(venta):
    """[(SaleItem, vendida, ya_devuelta, disponible)] para el formulario."""
    filas = []
    for it in venta.items.select_related('producto'):
        dev = _devuelto(it)
        filas.append((it, it.cantidad, dev, it.cantidad - dev))
    return filas


def _venta_bloqueada(venta):
    venta = Sale.objects.select_for_update().select_related('empresa').get(pk=venta.pk)
    if venta.estado != Sale.Estado.COMPLETADA:
        raise ValueError('Solo se pueden emitir notas sobre una venta completada.')
    return venta


def _validar_metodo(empresa, metodo, obligatorio, accion):
    if metodo is None:
        if obligatorio:
            raise ValueError(f'Selecciona el método de pago para {accion}.')
        return None
    if metodo.company.empresa_id != empresa.pk or not metodo.activo or metodo.codigo in FORMAS_NO_REEMBOLSO:
        raise ValueError('Método de pago inválido o inactivo.')
    return metodo


def _es_caja(metodo):
    return metodo.codigo == 'efectivo' or metodo.afecta_caja


def _mover_dinero(nota, venta, usuario, metodo, valor, ingreso):
    """Registra la salida (reembolso) o entrada (cobro) de dinero de la nota."""
    concepto = f'{"Cobro" if ingreso else "Devolución"} {nota.numero} ({venta.numero})'
    sesion = caja.caja_abierta_de(usuario, venta.empresa)
    if sesion:
        sesion.validar_metodo(metodo)
    if _es_caja(metodo):
        if sesion is None:
            raise ValueError('Debes abrir tu caja para ' + ('recibir' if ingreso else 'devolver') + ' dinero en efectivo.')
        CashMovement.objects.create(
            sesion=sesion, usuario=usuario, valor=valor, concepto=concepto, descripcion=concepto,
            tipo=CashMovement.Tipo.INGRESO if ingreso else CashMovement.Tipo.AJUSTE_NEGATIVO,
            origen=CashMovement.Origen.VENTA,
            venta_relacionada=venta if venta.sesion_caja_id == sesion.pk else None)
        return sesion
    tipo = tesoreria.MovimientoMetodoPago.Tipo.INGRESO if ingreso else tesoreria.MovimientoMetodoPago.Tipo.EGRESO
    sesion_configurada = sesion if sesion and sesion.caja_id else None
    tesoreria.registrar(metodo, tipo, valor, concepto, usuario=usuario,
                       sesion_id=sesion_configurada.pk if sesion_configurada else None)
    return sesion_configurada


def _ya_emitida(empresa, token):
    return NotaVenta.objects.filter(empresa=empresa, token=token).first() if token else None


@transaction.atomic
def crear_nota_credito(venta, usuario, devoluciones, motivo, detalle='', metodo=None, reingresa_stock=True, token='', *, reingresa_receta=False):
    """`devoluciones`: {id_de_SaleItem: cantidad}. Devuelve la `NotaVenta`."""
    previa = _ya_emitida(venta.empresa, token)
    if previa is not None:
        return previa
    venta = _venta_bloqueada(venta)
    empresa = venta.empresa
    if motivo not in NotaVenta.Motivo.values or motivo in (NotaVenta.Motivo.INTERESES,):
        raise ValueError('Selecciona un motivo válido para la nota crédito.')
    if len((detalle or '').strip()) < 5:
        raise ValueError('Describe el detalle de la nota (mínimo 5 caracteres).')
    items = {i.pk: i for i in venta.items.select_related('producto')}
    lineas = []
    for item_id, cant in devoluciones.items():
        item = items.get(int(item_id))
        if item is None:
            raise ValueError('Ítem de venta inválido.')
        cant = cantidad_decimal(cant, item.producto.unidad_medida)
        if cant == 0:
            continue
        if cant < 0:
            raise ValueError('Ítem de venta inválido.')
        disponible = item.cantidad - _devuelto(item)
        if cant > disponible:
            raise ValueError(f'No puedes devolver {cant} de «{item.producto.nombre}»: solo quedan {disponible} por devolver.')
        lineas.append((item, cant))
    if not lineas:
        raise ValueError('Indica al menos una unidad a devolver.')

    base = sum((i.subtotal for i in items.values()), CERO) or Decimal('1')
    ratio = venta.total / base
    base_cupon = sum((i.subtotal for i in items.values() if i.producto_id in venta.cupon_productos), CERO)
    ya_acreditado = NotaVenta.objects.filter(venta=venta, tipo=NotaVenta.Tipo.CREDITO).aggregate(s=Sum('valor'))['s'] or CERO
    detalle_lineas, valor = [], CERO
    for item, cant in lineas:
        resto_total = cant + _devuelto(item) == item.cantidad
        ratio_item = ratio
        if base_cupon:
            ratio_item = 1 - venta.descuento_valor / base_cupon if item.producto_id in venta.cupon_productos else 1
        unitario = (item.subtotal * ratio_item / item.cantidad).quantize(CENTAVO)
        sub = (item.subtotal * ratio_item - unitario * _devuelto(item)).quantize(CENTAVO) if resto_total else unitario * cant
        detalle_lineas.append((item, cant, unitario, sub))
        valor += sub
    if ya_acreditado + valor > venta.total:
        valor = venta.total - ya_acreditado                    # absorbe diferencias de redondeo
    if valor <= 0:
        raise ValueError('La nota crédito no tiene valor para reconocer.')

    credito = getattr(venta, 'credito', None)
    if credito is not None:
        credito = type(credito).objects.select_for_update().get(pk=credito.pk)
    aplicado = CERO
    if credito is not None and credito.estado == credito.Estado.ACTIVO:
        aplicado = min(valor, credito.saldo_pendiente)
    reembolso = valor - aplicado
    metodo = _validar_metodo(empresa, metodo, reembolso > 0, 'devolver el dinero al cliente')
    from gastronomia.consumo_venta import reintegrar_receta_nota
    from gastronomia.models import ConsumoRecetaPOS

    reingresa_stock = reingresa_stock and any(item.movio_inventario for item, _ in lineas)
    reingresa_receta = reingresa_receta and ConsumoRecetaPOS.objects.filter(
        item_id__in=[item.pk for item, _ in lineas],
    ).exists()
    if reingresa_stock and hasattr(venta, 'orden_servicio'):
        reingresa_stock = False                                  # los repuestos de una reparación no vuelven por aquí
    if (reingresa_stock or reingresa_receta) and inventario.conteo_abierto(empresa) is not None:
        raise ValueError(inventario.MENSAJE_CONTEO_ABIERTO)

    nota = NotaVenta.objects.create(
        empresa=empresa, venta=venta, tipo=NotaVenta.Tipo.CREDITO, consecutivo=_siguiente_consecutivo(empresa, NotaVenta.Tipo.CREDITO),
        motivo=motivo, detalle=detalle.strip(), valor=valor, valor_a_cartera=aplicado,
        metodo_pago=metodo if reembolso > 0 else None, reingresa_stock=reingresa_stock or reingresa_receta, usuario=usuario, token=token or None)
    for item, cant, unitario, sub in detalle_lineas:
        NotaVentaItem.objects.create(nota=nota, item_venta=item, producto=item.producto, cantidad=cant,
                                     valor_unitario=unitario, subtotal=sub)
        if _devuelto(item) >= item.cantidad:
            garantias.anular_de_item(item)                       # devuelto por completo: la garantía deja de aplicar
        if reingresa_receta:
            reintegrar_receta_nota(nota, item, cant, usuario)
        if reingresa_stock and item.movio_inventario:
            pe = item.producto.para_empresa(empresa)
            pe.stock += cant
            pe.save(update_fields=['stock'])
            inventario.registrar_movimiento_pe(
                pe, cant, 'nota_credito', usuario=usuario, costo=pe.costo_promedio, documento=nota.numero,
                detalle=f'Devolución por nota crédito {nota.numero} (venta {venta.numero})', clave=f'nc:{nota.pk}:{item.pk}')
    if reembolso > 0:
        sesion = _mover_dinero(nota, venta, usuario, metodo, reembolso, ingreso=False)
        if sesion is not None:
            nota.sesion_caja = sesion
            NotaVenta.objects.filter(pk=nota.pk).update(sesion_caja=sesion)       # único dato que se completa tras crearla
    if credito is not None and credito.estado in (credito.Estado.ACTIVO, credito.Estado.PAGADO):
        credito.valor_total -= valor
        credito.saldo_pendiente -= aplicado
        if credito.estado == credito.Estado.ACTIVO and credito.saldo_pendiente <= 0:
            credito.saldo_pendiente, credito.estado = CERO, credito.Estado.PAGADO
        credito.save(update_fields=['valor_total', 'saldo_pendiente', 'estado'])
        if aplicado > 0 and credito.tipo == credito.Tipo.CREDITO:
            creditos._ajustar_saldo_cliente(credito.cliente, empresa, -aplicado)
        creditos.sincronizar_cuotas(credito)

    historial.registrar(
        venta, 'nota_credito', usuario, motivo=detalle,
        anterior={'total_acreditado': ya_acreditado},
        nuevo={'total_acreditado': ya_acreditado + valor, 'nota': nota.numero, 'valor': valor, 'a_cartera': aplicado,
               'reembolso': reembolso, 'metodo_reembolso': metodo.nombre if metodo else None,
               'items': [{'producto': i.producto.nombre, 'cantidad': c} for i, c, _, _ in detalle_lineas]},
        referencia=nota.numero)
    return nota


@transaction.atomic
def crear_nota_debito(venta, usuario, valor, motivo, detalle='', metodo=None, token=''):
    """Cargo adicional sobre una venta. Devuelve la `NotaVenta`."""
    previa = _ya_emitida(venta.empresa, token)
    if previa is not None:
        return previa
    venta = _venta_bloqueada(venta)
    empresa = venta.empresa
    valor = Decimal(valor).quantize(CENTAVO)
    if valor <= 0:
        raise ValueError('El valor de la nota débito debe ser mayor a cero.')
    if motivo not in (NotaVenta.Motivo.AJUSTE_PRECIO, NotaVenta.Motivo.INTERESES, NotaVenta.Motivo.ERROR_FACTURACION, NotaVenta.Motivo.OTRO):
        raise ValueError('Selecciona un motivo válido para la nota débito.')
    if len((detalle or '').strip()) < 5:
        raise ValueError('Describe el detalle de la nota (mínimo 5 caracteres).')
    credito = getattr(venta, 'credito', None)
    if credito is not None:
        credito = type(credito).objects.select_for_update().get(pk=credito.pk)
        if credito.estado == credito.Estado.ANULADO:
            raise ValueError('El crédito de esta venta está anulado.')
    a_cartera = valor if credito is not None else CERO
    metodo = _validar_metodo(empresa, metodo, credito is None, 'cobrar el valor adicional')

    nota = NotaVenta.objects.create(
        empresa=empresa, venta=venta, tipo=NotaVenta.Tipo.DEBITO, consecutivo=_siguiente_consecutivo(empresa, NotaVenta.Tipo.DEBITO),
        motivo=motivo, detalle=detalle.strip(), valor=valor, valor_a_cartera=a_cartera,
        metodo_pago=metodo, usuario=usuario, token=token or None)
    if credito is not None:
        credito.valor_total += valor
        credito.saldo_pendiente += valor
        credito.estado = credito.Estado.ACTIVO
        credito.save(update_fields=['valor_total', 'saldo_pendiente', 'estado'])
        if credito.tipo == credito.Tipo.CREDITO:
            creditos._ajustar_saldo_cliente(credito.cliente, empresa, valor)
        creditos.sincronizar_cuotas(credito)
    else:
        sesion = _mover_dinero(nota, venta, usuario, metodo, valor, ingreso=True)
        if sesion is not None:
            NotaVenta.objects.filter(pk=nota.pk).update(sesion_caja=sesion)
    historial.registrar(
        venta, 'nota_debito', usuario, motivo=detalle, anterior={},
        nuevo={'nota': nota.numero, 'valor': valor, 'a_cartera': a_cartera, 'metodo_cobro': metodo.nombre if metodo else None},
        referencia=nota.numero)
    return nota

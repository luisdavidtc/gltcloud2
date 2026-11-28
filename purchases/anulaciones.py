"""Reversa una compra confirmada cuando sus existencias pueden restituirse de forma exacta."""

from django.db import transaction
from django.utils import timezone

from accounting.models import AsientoContable, EstadoAsiento, OrigenAsiento
from accounting.services_movimientos import registrar_asiento_desde_origen
from cashregister.daily import fecha_operacion, validar_sesion_actual
from cashregister.models import CashMovement
from cashregister.services import caja_abierta_de
from company import tesoreria
from company.models import MovimientoMetodoPago
from inventory.models import MovimientoInventario, ProductoEmpresa
from inventory.services import conteo_abierto, registrar_movimiento_pe

from .contabilizacion import COMPRA
from .models import Compra, CuentaPorPagar, RecepcionMercancia


@transaction.atomic
def anular(empresa, usuario, pk, motivo):
    if (not usuario.is_active or usuario.rol_en(empresa) != 'admin'
            or not usuario.empresas_accesibles.filter(pk=empresa.pk).exists()):
        raise ValueError('Solo el administrador puede anular compras confirmadas.')
    motivo = motivo.strip()
    if not 5 <= len(motivo) <= 255:
        raise ValueError('Indica un motivo de 5 a 255 caracteres.')
    compra = Compra.objects.select_for_update().filter(
        empresa=empresa, pk=pk, estado=Compra.Estado.CONFIRMADA,
    ).first()
    if compra is None:
        raise ValueError('La compra ya no está confirmada.')
    from activos.models import Activo, Evento
    activos = list(Activo.objects.select_for_update().filter(
        empresa=empresa, compra_origen__item__compra=compra,
    ).order_by('pk'))
    if any(activo.fecha_baja or activo.depreciaciones.filter(asiento__isnull=False).exists() for activo in activos):
        raise ValueError('La compra tiene activos con baja o depreciación contabilizada.')
    if RecepcionMercancia.objects.filter(compra=compra).exists() or compra.transferencias.exists():
        raise ValueError('Esta compra tiene recepciones o traslados vinculados y requiere una devolución al proveedor.')
    cuenta = CuentaPorPagar.objects.select_for_update().filter(compra=compra).first()
    if cuenta and cuenta.saldo_pendiente != cuenta.valor_total:
        raise ValueError('Anula los abonos antes de anular la compra.')
    entradas = MovimientoInventario.objects.filter(empresa=empresa, clave__startswith=f'compra:{compra.pk}:')
    items = {f'compra:{compra.pk}:{item.pk}': item for item in compra.items.all()}
    movimientos = list(entradas.order_by('-pk'))
    if movimientos and conteo_abierto(empresa):
        raise ValueError('Finaliza el conteo de inventario antes de anular la compra.')
    afectados = {mov.producto_id for mov in movimientos}
    productos = {pe.producto_id: pe for pe in ProductoEmpresa.objects.select_for_update().filter(
        empresa=empresa, producto_id__in=afectados,
    ).order_by('producto_id')}
    claves = {mov.clave for mov in movimientos}
    if any(item.costo_promedio_anterior is not None and clave not in claves for clave, item in items.items()):
        raise ValueError('No se encontró el movimiento original de inventario.')
    if not movimientos and any(item.mueve_inventario for item in items.values()):
        raise ValueError('No se encontró el histórico necesario para restituir el inventario.')
    for producto_id in afectados:
        primero = min(mov.pk for mov in movimientos if mov.producto_id == producto_id)
        if MovimientoInventario.objects.filter(empresa=empresa, producto_id=producto_id, pk__gt=primero).exclude(
            pk__in=[mov.pk for mov in movimientos],
        ).exists():
            raise ValueError('Hay movimientos posteriores de inventario. Registra una devolución al proveedor.')
    for mov in movimientos:
        item = items.get(mov.clave)
        pe = productos.get(mov.producto_id)
        if not item or item.costo_promedio_anterior is None or not pe or pe.stock != mov.stock_posterior:
            raise ValueError('No se puede restituir exactamente el inventario original.')
        pe.stock = mov.stock_anterior
        pe.costo_promedio = item.costo_promedio_anterior
        pe.precio_compra = item.costo_compra_anterior
        pe.save(update_fields=['stock', 'costo_promedio', 'precio_compra'])
        registrar_movimiento_pe(
            pe, -mov.cantidad, MovimientoInventario.Origen.AJUSTE, usuario=usuario, costo=mov.costo_unitario,
            documento=compra.numero, detalle=f'Anulación de compra: {motivo}', clave=f'anular-compra:{mov.pk}',
            bodega=mov.bodega, estricta=True,
        )
    fecha = fecha_operacion(empresa)
    concepto = f'Anulación de compra {compra.numero}'
    if compra.paga_con_cuenta:
        pago = MovimientoMetodoPago.objects.filter(
            metodo=compra.metodo_pago, compra_id=pk, origen=MovimientoMetodoPago.Origen.COMPRA,
            tipo=MovimientoMetodoPago.Tipo.EGRESO,
        ).first()
        if pago is None:
            raise ValueError('No se encontró el movimiento original de tesorería.')
        tesoreria.registrar(pago.metodo, MovimientoMetodoPago.Tipo.INGRESO, pago.valor, concepto,
                            fecha=fecha, usuario=usuario, compra_id=pk, origen=MovimientoMetodoPago.Origen.COMPRA)
    elif compra.forma_pago == Compra.FormaPago.CONTADO:
        pago = CashMovement.objects.filter(compra_relacionada=compra, tipo=CashMovement.Tipo.EGRESO).first()
        if pago is None:
            raise ValueError('No se encontró el movimiento original de caja.')
        sesion = validar_sesion_actual(caja_abierta_de(usuario, empresa), usuario, empresa, roles=('admin',))
        CashMovement.objects.create(sesion=sesion, usuario=usuario, tipo=CashMovement.Tipo.INGRESO,
                                    concepto=concepto, descripcion=motivo, valor=pago.valor,
                                    origen=CashMovement.Origen.COMPRA)
    elif cuenta:
        cuenta.saldo_pendiente, cuenta.estado = 0, CuentaPorPagar.Estado.ANULADA
        cuenta.save(update_fields=['saldo_pendiente', 'estado'])

    asiento = AsientoContable.objects.filter(empresa=empresa, origen_modelo=COMPRA, origen_id=pk,
                                             estado=EstadoAsiento.CONTABILIZADO).first()
    if asiento:
        registrar_asiento_desde_origen(
            empresa, usuario, origen=OrigenAsiento.COMPRA, origen_modelo='purchases.Compra.anulacion', origen_id=pk,
            fecha=fecha, concepto=concepto,
            lineas=[{'cuenta': linea.cuenta_id, 'debito': linea.credito, 'credito': linea.debito}
                    for linea in asiento.lineas.all()],
        )
    compra.estado, compra.fecha_anulacion = Compra.Estado.ANULADA, timezone.now()
    compra.anulado_por, compra.motivo_anulacion = usuario, motivo
    compra.save(update_fields=['estado', 'fecha_anulacion', 'anulado_por', 'motivo_anulacion'])
    for activo in activos:
        activo.compra_anulada = True
        activo.save(update_fields=['compra_anulada'])
        Evento.objects.create(activo=activo, tipo=Evento.Tipo.ANULACION, fecha=fecha, detalle=motivo, usuario=usuario)
    return compra

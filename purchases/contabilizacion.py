"""Asientos de compras para empresas con cuentas de destino configuradas."""

from collections import defaultdict
from decimal import Decimal

from django.utils import timezone

from accounting.models import AsientoContable, ConfiguracionContable, EstadoAsiento, OrigenAsiento
from accounting.services_movimientos import registrar_asiento_desde_origen
from company.tesoreria import CODIGO_CAJA_MAYOR
from core.modulos import asientos_automaticos_habilitados

COMPRA = 'purchases.Compra'
ABONO = 'purchases.AbonoCuentaPorPagar'


def _config(empresa):
    return ConfiguracionContable.objects.filter(empresa=empresa).first()


def _cuenta_liquidez(config, metodo):
    if metodo is None or metodo.afecta_caja or metodo.codigo in ('efectivo', CODIGO_CAJA_MAYOR):
        return config.cuenta_caja_id
    return config.cuenta_banco_id


def importes(compra, items):
    """Importes por destino usando el mismo descuento global del documento."""
    neto = compra.subtotal - compra.descuento_valor
    for item, valor in compra.importes_lineas(items, compra.subtotal, neto):
        iva, otro = item.impuestos(compra, valor)
        total = valor if compra.costos_incluyen_iva else valor + iva + otro
        yield item, total, iva


def costos_por_item(compra, filas):
    valores = {item.pk: total - iva for item, total, iva in filas}
    if valores:
        mayor = max(valores, key=valores.get)
        valores[mayor] += compra.total - compra.iva_valor - sum(valores.values())
    return valores


def contabilizar_compra(compra, items, usuario):
    if not asientos_automaticos_habilitados(compra.empresa):
        return
    tiene_activos = any(item.es_activo_fijo and item.categoria_activo_id for item in items)
    config = _config(compra.empresa)
    if config is None or compra.total <= 0:
        if tiene_activos:
            raise ValueError('Configura Contabilidad y registra un costo positivo para la compra de activos.')
        return
    contrapartida = (config.cuenta_proveedores_id if compra.forma_pago == compra.FormaPago.CREDITO
                     else _cuenta_liquidez(config, compra.metodo_pago))
    if not contrapartida or (compra.iva_valor and not config.cuenta_iva_descontable_id):
        if tiene_activos:
            raise ValueError('Configura las cuentas de pago e impuestos de la compra de activos.')
        return
    debitos = defaultdict(Decimal)
    filas = list(importes(compra, items))
    valores = costos_por_item(compra, filas) if tiene_activos else {}
    for item, total, iva in filas:
        if item.es_activo_fijo:
            cuenta = item.categoria_activo.cuenta_activo_id if item.categoria_activo_id else config.cuenta_activos_compras_id
        elif item.mueve_inventario:
            cuenta = config.cuenta_inventario_compras_id
        else:
            cuenta = config.cuenta_servicios_compras_id
        if not cuenta:
            if tiene_activos:
                raise ValueError('Falta una cuenta contable para uno de los destinos de la compra.')
            return
        debitos[cuenta] += valores.get(item.pk, total - iva)
    destino = max(debitos, key=debitos.get)
    debitos[destino] += compra.total - compra.iva_valor - sum(debitos.values())
    if compra.iva_valor:
        debitos[config.cuenta_iva_descontable_id] += compra.iva_valor
    return registrar_asiento_desde_origen(
        compra.empresa, usuario, origen=OrigenAsiento.COMPRA, origen_modelo=COMPRA, origen_id=compra.pk,
        fecha=compra.fecha_documento or timezone.localdate(compra.fecha_confirmacion),
        concepto=f'Compra {compra.numero}', referencia=compra.numero_factura_proveedor,
        lineas=[{'cuenta': id_cuenta, 'debito': valor} for id_cuenta, valor in debitos.items() if valor]
        + [{'cuenta': contrapartida, 'credito': compra.total}],
    )


def contabilizar_abono(abono, fecha, detalle):
    compra = abono.cuenta.compra
    empresa = compra.empresa
    if not asientos_automaticos_habilitados(empresa):
        return
    asientos = AsientoContable.objects.filter(empresa=empresa, estado=EstadoAsiento.CONTABILIZADO)
    if abono.reversa_de_id:
        original = asientos.filter(origen_modelo=ABONO, origen_id=abono.reversa_de_id).first()
        if original is None:
            return
        lineas = [{'cuenta': linea.cuenta_id, 'debito': linea.credito, 'credito': linea.debito}
                  for linea in original.lineas.all()]
    else:
        config = _config(empresa)
        if config is None:
            return
        asiento = asientos.filter(origen_modelo=COMPRA, origen_id=compra.pk).first()
        if asiento is None:
            return
        pagar = asiento.lineas.filter(credito__gt=0).values_list('cuenta_id', flat=True).first()
        liquidez = _cuenta_liquidez(config, abono.metodo)
        if not pagar or not liquidez:
            raise ValueError('Configura las cuentas contables de caja o bancos antes de registrar este abono.')
        lineas = [{'cuenta': pagar, 'debito': abono.valor}, {'cuenta': liquidez, 'credito': abono.valor}]
    return registrar_asiento_desde_origen(
        empresa, abono.usuario, origen=OrigenAsiento.COMPRA, origen_modelo=ABONO,
        origen_id=abono.pk, fecha=fecha, concepto=detalle, lineas=lineas,
    )

"""
Lógica de negocio de purchases que no pertenece a una vista ni a un
modelo: orquesta la confirmación de una compra.

Mismo criterio que separa `cashregister.services` de
`cashregister.views` en el resto del proyecto — y el lugar donde vive
la exigencia central de esta fase: **una única transacción atómica**
que deja consistentes Compras, Inventario, Caja y Cuentas por pagar.

Quien llama a `confirmar_compra()` (la vista `purchase_create`, Fase 2)
debe hacerlo ya dentro de su propio manejo de errores — esta función
deja que cualquier excepción se propague para que la transacción se
revierta completa; no atrapa errores silenciosamente en ningún punto.
"""

from collections import defaultdict
from datetime import timedelta
from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from cashregister import services as cashregister_services
from inventory import services as inventory_services

from inventory.cantidades import cantidad_decimal
from inventory.models import ProductoEmpresa

from .contabilizacion import contabilizar_compra, costos_por_item, importes
from .models import ActivoFijoCompra, Compra, CuentaPorPagar, RecepcionMercancia


def _normalizar_repartos(compra, items, distribucion, costos):
    """Unifica el reparto de una compra en una lista de dicts
    `{producto, empresa, cantidad, costo}` y lo valida COMPLETO antes
    de tocar la base de datos.

    Fuente: el parámetro `distribucion` (formato antiguo
    `{item_id: [{'empresa', 'cantidad'}]}`) si se pasa; si no, los
    `CompraReparto` guardados en la compra (Fase 3). El costo de cada
    traslado es el costo promedio ponderado de los ítems de ese producto
    en la compra. Lanza `ValueError` si algún reparto es inválido o
    supera lo comprado.
    """
    comprado = defaultdict(int)
    costo_total = defaultdict(Decimal)
    for it in items:
        if not it.mueve_inventario:
            continue
        comprado[it.producto_id] += it.cantidad
        costo_total[it.producto_id] += costos[it.pk] * it.cantidad

    filas = []
    if distribucion:
        item_por_id = {i.pk: i for i in items}
        for item_id, lista in distribucion.items():
            item = item_por_id.get(item_id)
            if item is None or not item.mueve_inventario:
                raise ValueError('El reparto incluye un ítem que no pertenece a la compra.')
            for r in lista:
                filas.append((item.producto, r['empresa'], cantidad_decimal(r['cantidad'], item.producto.unidad_medida)))
    else:
        for r in compra.repartos.select_related('producto', 'empresa_destino'):
            filas.append((r.producto, r.empresa_destino, r.cantidad))

    repartido = defaultdict(int)
    for producto, empresa, cantidad in filas:
        if cantidad <= 0:
            raise ValueError('La cantidad de cada reparto debe ser mayor que cero.')
        if producto.pk not in comprado:
            raise ValueError(f'"{producto}" está en el reparto pero no en la compra.')
        if not producto.inventariable:
            raise ValueError(f'El servicio "{producto}" no se puede repartir como mercancía.')
        repartido[producto.pk] += cantidad
    for item in items:
        if repartido.get(item.producto_id, 0) > comprado[item.producto_id]:
            raise ValueError(
                f'El reparto de "{item.producto}" ({repartido[item.producto_id]}) supera la '
                f'cantidad comprada ({comprado[item.producto_id]}).'
            )

    return [
        {
            'producto': producto, 'empresa': empresa, 'cantidad': cantidad,
            'costo': (costo_total[producto.pk] / comprado[producto.pk]).quantize(Decimal('0.01')),
        }
        for producto, empresa, cantidad in filas
    ]


@transaction.atomic
def confirmar_compra(compra, *, sesion_caja=None, usuario=None, distribucion=None):
    """Confirma una compra en BORRADOR: actualiza inventario, registra el
    movimiento de caja (si es de contado) o crea la cuenta por pagar (si
    es a crédito), y marca la compra como CONFIRMADA — todo dentro de
    una única transacción atómica.

    Parámetros:
    - `compra`: instancia de `Compra` en estado BORRADOR, con sus
      `items` ya guardados (la vista los crea antes de llamar a esta
      función, igual que `sale_create` arma los `SaleItem` antes de
      llamar a `recalcular()`).
    - `sesion_caja`: la `CashSession` abierta del usuario, requerida
      únicamente si `compra.forma_pago == Compra.FormaPago.CONTADO`.
      Se recibe como parámetro (no se resuelve aquí) porque resolver
      "la caja abierta de este usuario" es responsabilidad de la vista
      (mismo patrón que `sale_create`, que llama a
      `cashregister_services.caja_abierta_de` dos veces: antes de
      mostrar el formulario y otra vez dentro de la transacción, por si
      se cerró la caja entre medio).
    - `usuario` (Fase Ñ): quien confirma la compra — requerido solo si
      se pasa `distribucion` (queda como `usuario` de cada
      `TransferenciaInventario` generada).
    - `distribucion` (Fase Ñ, ver tenants/PLAN_CATALOGO_MAESTRO_MULTIEMPRESA.md,
      sección 3): compras centralizadas — reparto opcional de parte de
      lo comprado hacia otras empresas. Formato:
      `{item_id: [{'empresa': Empresa, 'cantidad': int}, ...]}`.
      Si no se pasa, se usa el reparto guardado en la compra
      (`Compra.repartos`, Fase 3). La compra siempre entra completa al
      stock de `compra.empresa` primero (paso 1 de abajo); el reparto es
      un segundo paso que RESTA de `compra.empresa` y crea un traslado
      PENDIENTE hacia cada sucursal: el stock solo entra a la sucursal
      cuando ella lo confirma — ver `inventory.services.solicitar_traslado`.
      La suma repartida de un ítem nunca puede superar la cantidad
      comprada de ese ítem; se valida antes de tocar la base de datos.

    Lanza `ValueError` (sin dejar nada a medias, gracias al
    `transaction.atomic()`) si:
    - la compra no tiene ítems,
    - `forma_pago == CONTADO` y no se recibió `sesion_caja`,
    - la compra no está en estado BORRADOR,
    - `distribucion` reparte más unidades de las compradas en algún ítem,
    - `distribucion` se pasó sin `usuario`.

    Devuelve la propia `compra`, ya actualizada.
    """
    estado_actual = Compra.objects.select_for_update().values_list('estado', flat=True).get(pk=compra.pk)
    if compra.estado != Compra.Estado.BORRADOR or estado_actual != Compra.Estado.BORRADOR:
        raise ValueError('Solo se puede confirmar una compra que está en borrador.')

    items = list(compra.items.select_related('producto').order_by('pk'))
    if not items:
        raise ValueError('La compra debe tener al menos un producto para poder confirmarse.')
    if any(item.es_activo_fijo and item.categoria_activo_id for item in items):
        type(compra.empresa).objects.select_for_update().get(pk=compra.empresa_id)
        factura = compra.numero_factura_proveedor.strip()
        if factura and Compra.objects.filter(
            empresa_id=compra.empresa_id, proveedor_id=compra.proveedor_id,
            numero_factura_proveedor__iexact=factura, estado=Compra.Estado.CONFIRMADA,
        ).exclude(pk=compra.pk).exists():
            raise ValueError('Ya existe una compra confirmada con esa factura del proveedor.')

    if compra.forma_pago == Compra.FormaPago.CONTADO and not compra.paga_con_cuenta and sesion_caja is None:
        raise ValueError('Debe haber una caja abierta para confirmar una compra de contado.')

    # Reparto a sucursales (Fase 3): validado completo ANTES de tocar la
    # base de datos. Quien figura en los traslados es quien confirma
    # (`usuario`) o, si no se pasa, quien creó la compra.
    compra.recalcular(guardar=False)
    importes_compra = list(importes(compra, items))
    costos = {
        item.pk: ((total - iva) / item.cantidad).quantize(Decimal('0.01')) if item.cantidad else Decimal('0')
        for item, total, iva in importes_compra
    }
    repartos = _normalizar_repartos(compra, items, distribucion, costos)
    usuario_traslado = usuario or compra.creado_por
    if repartos and usuario_traslado is None:
        raise ValueError('Se requiere el usuario que confirma para registrar el reparto entre empresas.')

    with transaction.atomic():
        if compra.forma_pago == Compra.FormaPago.CONTADO and not compra.paga_con_cuenta:
            from cashregister.daily import validar_sesion_actual
            sesion_caja = validar_sesion_actual(sesion_caja, usuario or compra.creado_por, compra.empresa, roles=('admin', 'vendedor', 'compras'))
        # 1) Inventario: entra el stock de cada ítem en la empresa que
        #    compra, vía el servicio reutilizable (nunca se toca
        #    ProductoEmpresa directamente aquí) — Fase N.
        #    Si la compra es la factura de una Recepción de mercancía
        #    (`recepcion_origen`), el stock YA entró al confirmar esa recepción:
        #    no se vuelve a sumar (evita duplicar inventario y Kardex).
        stock_ya_ingresado = RecepcionMercancia.objects.filter(compra=compra).exists()
        for item in ([] if stock_ya_ingresado else items):
            if not item.mueve_inventario:
                continue
            anterior = ProductoEmpresa.objects.select_for_update().get(pk=item.producto.para_empresa(compra.empresa).pk)
            item.costo_promedio_anterior = anterior.costo_promedio
            item.costo_compra_anterior = anterior.precio_compra
            item.save(update_fields=['costo_promedio_anterior', 'costo_compra_anterior'])
            costo_neto = costos[item.pk]
            pe_compra = inventory_services.registrar_entrada_inventario(
                item.producto, compra.empresa, item.cantidad, costo_neto,
            )
            inventory_services.registrar_movimiento_pe(
                pe_compra, item.cantidad, 'compra', usuario=usuario or compra.creado_por,
                costo=costo_neto, documento=compra.numero, detalle='Compra confirmada',
                clave=f'compra:{compra.pk}:{item.pk}', bodega=compra.bodega, estricta=True,
            )

        # 1.b) Reparto a sucursales (Fase 3): cada reparto sale del stock de
        #      `compra.empresa` YA (queda "en tránsito") y se crea un traslado
        #      PENDIENTE; la sucursal suma el stock solo cuando lo confirma
        #      (inventory.services.confirmar_recepcion). Si algo falla aquí
        #      (p. ej. producto no habilitado en la sucursal), se revierte
        #      la compra completa.
        for r in repartos:
            inventory_services.solicitar_traslado(
                r['producto'], compra.empresa, r['empresa'], r['cantidad'], usuario_traslado,
                observaciones=f'Reparto de la compra {compra.numero}',
                compra_origen=compra, costo_unitario=r['costo'],
            )

        # 3) Caja o Cuenta por pagar, según la forma de pago.
        if compra.paga_con_cuenta:
            compra.estado_pago = Compra.EstadoPago.PAGADA
        elif compra.forma_pago == Compra.FormaPago.CONTADO:
            compra.sesion_caja = sesion_caja
            compra.estado_pago = Compra.EstadoPago.PAGADA
        else:
            compra.estado_pago = Compra.EstadoPago.PENDIENTE

        compra.estado = Compra.Estado.CONFIRMADA
        compra.fecha_confirmacion = timezone.now()
        compra.save()
        from activos.services import registrar_adquisicion
        costos_contables = costos_por_item(compra, importes_compra)
        for item, total_item, _ in importes_compra:
            if item.es_activo_fijo:
                registro = ActivoFijoCompra.objects.create(
                    item=item, empresa=compra.empresa, cantidad=item.cantidad, costo_adquisicion=total_item,
                    fecha_adquisicion=compra.fecha_documento or timezone.localdate(compra.fecha_confirmacion),
                    registrado_por=usuario or compra.creado_por,
                )
                registrar_adquisicion(registro, costos_contables[item.pk])

        if compra.paga_con_cuenta:
            # Pagada con un método que lleva saldo (banco, CAJA MAYOR…): se
            # descuenta de ese saldo; si no alcanza, se revierte toda la compra.
            from company.tesoreria import egreso_por_compra
            try:
                egreso_por_compra(compra, usuario or compra.creado_por)
            except ValueError as e:
                msg = str(e)
                if 'Saldo insuficiente' in msg:
                    msg = f'No se pudo pagar la compra {compra.numero}. {msg}'
                raise ValueError(msg) from e
        elif compra.forma_pago == Compra.FormaPago.CONTADO:
            cashregister_services.registrar_compra_en_caja(compra, usuario=usuario)
        else:
            dias_plazo = compra.proveedor.condicion_pago_dias or 0
            fecha_documento = compra.fecha_documento or timezone.localdate(compra.fecha_confirmacion)
            fecha_vencimiento = compra.vencimiento_documento or fecha_documento + timedelta(days=dias_plazo)
            CuentaPorPagar.objects.create(
                compra=compra,
                fecha_vencimiento=fecha_vencimiento,
                valor_total=compra.total,
                saldo_pendiente=compra.total,
                estado=CuentaPorPagar.Estado.PENDIENTE,
            )
        contabilizar_compra(compra, items, usuario or compra.creado_por)

    return compra


def guardar_borrador(compra):
    """Guarda una compra en BORRADOR sin tocar inventario, caja ni
    cuentas por pagar — nada de lo que hace `confirmar_compra` ocurre
    hasta que el usuario confirme explícitamente. Solo recalcula los
    totales visibles."""
    compra.recalcular(guardar=False)
    compra.save()
    return compra

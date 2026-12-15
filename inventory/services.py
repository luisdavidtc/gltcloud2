"""
Lógica de negocio de inventory que orquesta cambios sobre el stock/costo
por empresa (`ProductoEmpresa`, Fase N) y necesita quedar en un solo
lugar reutilizable — mismo criterio que separa `cashregister.services`
de `cashregister.views` en el resto del proyecto.

Hoy la usa `purchases` (al confirmar una compra) y, desde la Fase Ñ,
también las transferencias de inventario entre empresas. Cualquier
flujo futuro que también deba entrar mercancía (ajustes de inventario,
devoluciones de clientes) debe llamar a esta misma función en vez de
tocar `ProductoEmpresa` directamente desde una vista o un modelo.

Fase N (ver tenants/PLAN_CATALOGO_MAESTRO_MULTIEMPRESA.md): esta
función pasó de operar sobre `Product.stock`/`Product.precio_compra`
(campos heredados, ya no se tocan desde aquí) a operar sobre el
`ProductoEmpresa` de la empresa que recibe la mercancía — el mismo
producto maestro puede recibir entradas de inventario en varias
empresas a la vez, cada una con su propio stock y costo promedio.
"""

from decimal import Decimal

from .cantidades import cantidad_decimal


def registrar_entrada_inventario(producto, empresa, cantidad, costo_unitario, *, guardar=True):
    """Aumenta el stock de `producto` **en `empresa`** en `cantidad`
    unidades y recalcula el costo promedio ponderado de esa empresa a
    partir del costo de esta entrada — nunca toca el stock/costo de
    ninguna otra empresa, aunque el producto sea compartido.

    Fórmula (costo promedio ponderado):

        nuevo_costo = (stock_actual * costo_actual + cantidad * costo_unitario)
                      / (stock_actual + cantidad)

    Debe llamarse dentro de una transacción atómica ya abierta por
    quien orquesta la operación completa (ver
    `purchases.services.confirmar_compra`), igual que antes.

    No hace nada si `cantidad` es 0 o negativa. Devuelve el
    `ProductoEmpresa` actualizado (creándolo si `producto` todavía no
    tenía disponibilidad en `empresa` — no debería pasar en el flujo
    normal, porque solo se compra lo que ya está habilitado, pero no
    se lanza una excepción por un dato faltante).
    """
    pe = producto.para_empresa(empresa)
    if not producto.inventariable or cantidad is None or cantidad <= 0:
        return pe

    cantidad = cantidad_decimal(cantidad, producto.unidad_medida)
    costo_unitario = Decimal(costo_unitario or 0)

    stock_anterior = Decimal(pe.stock)
    costo_anterior = pe.costo_promedio or Decimal('0')

    nuevo_stock = stock_anterior + cantidad
    if nuevo_stock > 0 and stock_anterior >= 0:
        nuevo_costo = (
            (stock_anterior * costo_anterior) + (cantidad * costo_unitario)
        ) / nuevo_stock
    else:
        nuevo_costo = costo_unitario

    pe.stock = nuevo_stock
    pe.costo_promedio = nuevo_costo.quantize(Decimal('0.01'))
    # `precio_compra` de la empresa se actualiza también al último
    # costo de compra (distinto del promedio ponderado, que vive en
    # costo_promedio) — mismo criterio que ya existía antes de la Fase N.
    pe.precio_compra = costo_unitario.quantize(Decimal('0.01'))

    if guardar:
        pe.save(update_fields=['stock', 'costo_promedio', 'precio_compra'])

    return pe


def registrar_salida_inventario(producto, empresa, cantidad, *, guardar=True):
    """Resta `cantidad` del stock de `producto` **en `empresa`** — usado
    por `TransferenciaInventario` (Fase Ñ) para descontar de la empresa
    de origen. No permite dejar el stock en negativo (lanza
    `ValueError`; quien llama debe validar cupo suficiente antes, mismo
    criterio que las validaciones de venta a crédito en `clients`)."""
    pe = producto.para_empresa(empresa)
    if cantidad is None or cantidad <= 0:
        return pe
    cantidad = cantidad_decimal(cantidad, producto.unidad_medida)
    if Decimal(pe.stock) < cantidad:
        raise ValueError(
            f'Stock insuficiente en {empresa}: hay {pe.stock}, se intentaron '
            f'transferir {cantidad}.'
        )
    pe.stock = Decimal(pe.stock) - cantidad
    if guardar:
        pe.save(update_fields=['stock'])
    return pe


# ---------------------------------------------------------------------------
# Traslados con confirmación (Fase 2 de sucursales)
#
# Flujo: la matriz SOLICITA (stock sale del origen y queda "en tránsito",
# estado PENDIENTE) → la sucursal CONFIRMA (entra a su stock, COMPLETADA) o
# RECHAZA (vuelve al origen, CANCELADA) → la matriz también puede CANCELAR
# mientras siga pendiente. Todo en transacción atómica y bloqueando la
# fila del traslado, para que una doble confirmación (dos pestañas, doble
# clic) no pueda sumar el stock dos veces.
# ---------------------------------------------------------------------------

def registrar_reintegro_inventario(producto, empresa, cantidad):
    """Devuelve `cantidad` unidades al stock de `empresa` SIN tocar
    costos (a diferencia de `registrar_entrada_inventario`, que
    recalcula el costo promedio): se usa solo para deshacer una salida
    por traslado rechazado o cancelado."""
    pe = producto.para_empresa(empresa)
    pe.stock = Decimal(pe.stock) + cantidad_decimal(cantidad, producto.unidad_medida)
    pe.save(update_fields=['stock'])
    return pe


def grupo_de(empresa):
    """Id del grupo de una empresa: el de su matriz si es sucursal, o el
    suyo propio si es (o puede ser) la matriz."""
    return empresa.empresa_principal_id or empresa.pk


def mismo_grupo(empresa_a, empresa_b):
    """True si son dos empresas DISTINTAS del mismo grupo (la matriz y
    sus sucursales, o dos sucursales de la misma matriz)."""
    return empresa_a.pk != empresa_b.pk and grupo_de(empresa_a) == grupo_de(empresa_b)


def _asegurar_producto_en_empresa(producto, empresa_destino, empresa_origen=None):
    """Garantiza que `producto` esté habilitado (ProductoEmpresa activo)
    en `empresa_destino`. Si no existe la fila o está inactiva, la crea
    o reactiva conservando código/nombre/descripción del maestro y
    copiando precios/costo/stock_mínimo desde la disponibilidad del
    origen (si existe) para no dejar ceros arbitrarios.

    No duplica el Product maestro ni genera códigos nuevos: es el mismo
    registro de catálogo compartido, solo se habilita la sucursal.
    También asegura la categoría en cascada.
    """
    from .models import ProductoEmpresa

    pe_destino = producto.disponibilidad.filter(empresa=empresa_destino).first()
    pe_origen = None
    if empresa_origen is not None:
        pe_origen = producto.disponibilidad.filter(empresa=empresa_origen).first()

    if pe_destino is not None and pe_destino.activo:
        return pe_destino

    # Valores a copiar del origen (o del maestro heredado) para conservar
    # la información operativa original del producto.
    stock_minimo = pe_origen.stock_minimo if pe_origen else getattr(producto, 'stock_minimo', 0) or 0
    precio_compra = (
        pe_origen.precio_compra if pe_origen and pe_origen.precio_compra
        else getattr(producto, 'precio_compra', 0) or 0
    )
    precio_venta = (
        pe_origen.precio_venta if pe_origen and pe_origen.precio_venta
        else getattr(producto, 'precio_venta', 0) or 0
    )
    costo_promedio = (
        pe_origen.costo_promedio if pe_origen and pe_origen.costo_promedio
        else Decimal('0')
    )

    if pe_destino is None:
        pe_destino = ProductoEmpresa.objects.create(
            producto=producto,
            empresa=empresa_destino,
            activo=True,
            stock=0,
            stock_minimo=stock_minimo,
            precio_compra=precio_compra,
            precio_venta=precio_venta,
            costo_promedio=costo_promedio,
        )
    else:
        # Existía pero estaba deshabilitado: reactivar y rellenar datos
        # si están en cero (no sobrescribir precios que ya hubiera puesto
        # la sucursal en el pasado).
        pe_destino.activo = True
        if not pe_destino.precio_venta and precio_venta:
            pe_destino.precio_venta = precio_venta
        if not pe_destino.precio_compra and precio_compra:
            pe_destino.precio_compra = precio_compra
        if not pe_destino.costo_promedio and costo_promedio:
            pe_destino.costo_promedio = costo_promedio
        if pe_destino.stock_minimo == 0 and stock_minimo:
            pe_destino.stock_minimo = stock_minimo
        pe_destino.save(update_fields=[
            'activo', 'precio_venta', 'precio_compra', 'costo_promedio', 'stock_minimo',
        ])

    # Cascada: la categoría también debe ser consultable en destino.
    if producto.categoria_id:
        producto.categoria.asegurar_disponible_en(empresa_destino)

    return pe_destino


def solicitar_traslado(producto, empresa_origen, empresa_destino, cantidad, usuario,
                       *, observaciones='', compra_origen=None, costo_unitario=None, lote=None):
    """Crea un traslado PENDIENTE de `empresa_origen` hacia `empresa_destino`
    y descuenta ya el stock del origen.

    Reglas (validadas aquí, no solo en el formulario): origen y destino
    deben ser empresas distintas del mismo grupo (matriz → sucursal,
    sucursal → matriz o sucursal → sucursal); cantidad positiva; stock
    suficiente en el origen.

    Si el producto existe en el catálogo maestro pero aún no está
    habilitado en la sucursal de destino, se asigna automáticamente
    (crea/reactiva ProductoEmpresa) conservando código, nombre,
    descripción, precios y costo del origen. No se duplica el producto
    ni se generan códigos nuevos: el catálogo maestro es compartido y
    cada sucursal mantiene existencias independientes.

    El costo del traslado es `costo_unitario` si se indica (p. ej. el
    costo de la compra que origina el reparto); si no, el costo promedio
    vigente del origen.
    Lanza `ValueError` sin dejar nada a medias."""
    from django.db import transaction
    from .models import TransferenciaInventario

    if not producto.inventariable:
        raise ValueError('Un servicio no se puede trasladar como inventario.')
    cantidad = cantidad_decimal(cantidad, producto.unidad_medida)
    if cantidad <= 0:
        raise ValueError('La cantidad a trasladar debe ser mayor que cero.')
    if not mismo_grupo(empresa_origen, empresa_destino):
        raise ValueError(
            'Solo se puede trasladar entre empresas del mismo grupo '
            '(la empresa principal y sus sucursales).'
        )
    if empresa_origen.pk == empresa_destino.pk:
        raise ValueError('El origen y el destino del traslado deben ser empresas distintas.')

    with transaction.atomic():
        # Auto-asignar el producto al destino si aún no está habilitado.
        _asegurar_producto_en_empresa(producto, empresa_destino, empresa_origen)

        pe_origen = producto.disponibilidad.select_for_update().filter(empresa=empresa_origen).first()
        if costo_unitario is not None:
            costo = Decimal(costo_unitario)
        else:
            costo = pe_origen.costo_promedio if pe_origen else Decimal('0')
        pe_salida = registrar_salida_inventario(producto, empresa_origen, cantidad)
        traslado = TransferenciaInventario.objects.create(
            producto=producto, empresa_origen=empresa_origen, empresa_destino=empresa_destino,
            cantidad=cantidad, costo_unitario=costo, compra_origen=compra_origen,
            usuario=usuario, estado=TransferenciaInventario.Estado.PENDIENTE,
            observaciones=observaciones, lote=lote,
        )
        registrar_movimiento_pe(
            pe_salida, -cantidad, 'traslado_salida', usuario=usuario, costo=costo,
            documento=f'TR-{traslado.pk:05d}', detalle=f'Enviado a {empresa_destino}',
            clave=f'traslado:{traslado.pk}:salida',
        )
        return traslado


def _traslado_pendiente_bloqueado(transferencia):
    from .models import TransferenciaInventario
    t = TransferenciaInventario.objects.select_for_update().get(pk=transferencia.pk)
    if t.estado != TransferenciaInventario.Estado.PENDIENTE:
        raise ValueError(
            f'Este traslado ya fue resuelto (estado: {t.get_estado_display()}); no se puede volver a procesar.'
        )
    return t


def confirmar_recepcion(transferencia, usuario, empresa_receptora):
    """La sucursal destino confirma que recibió la mercancía: suma al
    stock del destino (con el costo del traslado) y marca COMPLETADA.
    `empresa_receptora` debe ser exactamente el destino del traslado."""
    from django.db import transaction
    from django.utils import timezone
    from .models import TransferenciaInventario

    with transaction.atomic():
        t = _traslado_pendiente_bloqueado(transferencia)
        if t.empresa_destino_id != empresa_receptora.pk:
            raise ValueError('Solo la sucursal de destino puede confirmar este traslado.')
        pe_destino = registrar_entrada_inventario(t.producto, t.empresa_destino, t.cantidad, t.costo_unitario)
        registrar_movimiento_pe(
            pe_destino, t.cantidad, 'traslado_entrada', usuario=usuario, costo=t.costo_unitario,
            documento=f'TR-{t.pk:05d}', detalle=f'Recibido de {t.empresa_origen}',
            clave=f'traslado:{t.pk}:entrada',
        )
        t.estado = TransferenciaInventario.Estado.COMPLETADA
        t.resuelta_por = usuario
        t.fecha_resolucion = timezone.now()
        t.save(update_fields=['estado', 'resuelta_por', 'fecha_resolucion'])
        return t


def rechazar_recepcion(transferencia, usuario, empresa_receptora, motivo):
    """La sucursal destino rechaza el traslado: el stock vuelve al
    origen y queda CANCELADA con el motivo (obligatorio)."""
    from django.db import transaction
    from django.utils import timezone
    from .models import TransferenciaInventario

    motivo = (motivo or '').strip()
    if not motivo:
        raise ValueError('Indica el motivo del rechazo.')
    with transaction.atomic():
        t = _traslado_pendiente_bloqueado(transferencia)
        if t.empresa_destino_id != empresa_receptora.pk:
            raise ValueError('Solo la sucursal de destino puede rechazar este traslado.')
        pe_origen = registrar_reintegro_inventario(t.producto, t.empresa_origen, t.cantidad)
        registrar_movimiento_pe(
            pe_origen, t.cantidad, 'traslado_reintegro', usuario=usuario, costo=t.costo_unitario,
            documento=f'TR-{t.pk:05d}', detalle=f'Rechazado por {t.empresa_destino}',
            clave=f'traslado:{t.pk}:reintegro',
        )
        t.estado = TransferenciaInventario.Estado.CANCELADA
        t.resuelta_por = usuario
        t.fecha_resolucion = timezone.now()
        t.motivo_rechazo = f'Rechazado por la sucursal: {motivo}'
        t.save(update_fields=['estado', 'resuelta_por', 'fecha_resolucion', 'motivo_rechazo'])
        return t


def cancelar_traslado(transferencia, usuario, empresa_emisora, motivo=''):
    """El origen cancela un traslado todavía pendiente: el stock vuelve
    al origen. `empresa_emisora` debe ser exactamente el origen."""
    from django.db import transaction
    from django.utils import timezone
    from .models import TransferenciaInventario

    with transaction.atomic():
        t = _traslado_pendiente_bloqueado(transferencia)
        if t.empresa_origen_id != empresa_emisora.pk:
            raise ValueError('Solo la empresa de origen puede cancelar este traslado.')
        pe_origen = registrar_reintegro_inventario(t.producto, t.empresa_origen, t.cantidad)
        registrar_movimiento_pe(
            pe_origen, t.cantidad, 'traslado_reintegro', usuario=usuario, costo=t.costo_unitario,
            documento=f'TR-{t.pk:05d}', detalle='Cancelado por el origen',
            clave=f'traslado:{t.pk}:reintegro',
        )
        t.estado = TransferenciaInventario.Estado.CANCELADA
        t.resuelta_por = usuario
        t.fecha_resolucion = timezone.now()
        t.motivo_rechazo = f'Cancelado por el origen: {(motivo or "sin motivo").strip()}'
        t.save(update_fields=['estado', 'resuelta_por', 'fecha_resolucion', 'motivo_rechazo'])
        return t


# ---------------------------------------------------------------------------
# Traslados manuales con varias líneas (Fase 4): un "lote" agrupa las líneas
# de un mismo envío para confirmarlas, rechazarlas o cancelarlas juntas.
# ---------------------------------------------------------------------------

def solicitar_traslado_multiple(empresa_origen, empresa_destino, lineas, usuario, *, observaciones=''):
    """Crea un traslado PENDIENTE por cada `(producto, cantidad)` de
    `lineas`, todos con el mismo `lote`, en UNA transacción: si cualquier
    línea falla (stock insuficiente, grupo distinto…) no queda ninguna.
    Si un producto aún no está habilitado en el destino se asigna
    automáticamente (mismo criterio que `solicitar_traslado`). Las líneas
    repetidas del mismo producto se suman. Devuelve la lista de traslados
    creados."""
    import uuid
    from django.db import transaction

    acumulado = {}
    for producto, cantidad in lineas:
        previo = acumulado.get(producto.pk)
        acumulado[producto.pk] = (producto, (previo[1] if previo else 0) + cantidad_decimal(cantidad, producto.unidad_medida))
    if not acumulado:
        raise ValueError('Agrega al menos un producto al traslado.')

    lote = uuid.uuid4()
    with transaction.atomic():
        return [
            solicitar_traslado(
                producto, empresa_origen, empresa_destino, cantidad, usuario,
                observaciones=observaciones, lote=lote,
            )
            for producto, cantidad in acumulado.values()
        ]


def _pendientes_del_lote(lote, **filtro):
    from .models import TransferenciaInventario
    return list(
        TransferenciaInventario.objects.select_for_update()
        .filter(lote=lote, estado=TransferenciaInventario.Estado.PENDIENTE, **filtro)
        .order_by('id')
    )


def confirmar_lote(lote, usuario, empresa_receptora):
    """Confirma TODAS las líneas pendientes del lote dirigidas a
    `empresa_receptora`, en una sola transacción."""
    from django.db import transaction
    with transaction.atomic():
        pendientes = _pendientes_del_lote(lote, empresa_destino=empresa_receptora)
        if not pendientes:
            raise ValueError('No hay traslados pendientes de este lote para tu empresa.')
        return [confirmar_recepcion(t, usuario, empresa_receptora) for t in pendientes]


def rechazar_lote(lote, usuario, empresa_receptora, motivo):
    """Rechaza TODAS las líneas pendientes del lote dirigidas a
    `empresa_receptora` (motivo obligatorio); el stock vuelve al origen."""
    from django.db import transaction
    with transaction.atomic():
        pendientes = _pendientes_del_lote(lote, empresa_destino=empresa_receptora)
        if not pendientes:
            raise ValueError('No hay traslados pendientes de este lote para tu empresa.')
        return [rechazar_recepcion(t, usuario, empresa_receptora, motivo) for t in pendientes]


def cancelar_lote(lote, usuario, empresa_emisora, motivo=''):
    """Cancela TODAS las líneas pendientes del lote enviadas por
    `empresa_emisora`; el stock vuelve a su inventario."""
    from django.db import transaction
    with transaction.atomic():
        pendientes = _pendientes_del_lote(lote, empresa_origen=empresa_emisora)
        if not pendientes:
            raise ValueError('No hay traslados pendientes de este lote enviados por tu empresa.')
        return [cancelar_traslado(t, usuario, empresa_emisora, motivo) for t in pendientes]


# ---------------------------------------------------------------------------
# Conteo físico de inventario
#
# Un conteo es de UNA empresa. Mientras está ABIERTO se bloquea la
# facturación en esa empresa (ver `conteo_abierto`, usado por sales.views).
# Al aprobar, el stock de cada línea CONTADA pasa a lo contado; las líneas no
# contadas no se tocan. No se modifica el costo promedio.
# ---------------------------------------------------------------------------

MENSAJE_CONTEO_ABIERTO = (
    'Se está realizando un conteo de inventario; no se puede facturar en este momento.'
)


def conteo_abierto(empresa):
    """El conteo ABIERTO de `empresa` (o None)."""
    from .models import ConteoFisico
    if empresa is None:
        return None
    return ConteoFisico.objects.filter(empresa=empresa, estado=ConteoFisico.Estado.ABIERTO).first()


def iniciar_conteo(empresa, usuario, categoria=None, observaciones=''):
    """Abre un conteo de `empresa` (general, o de `categoria`) con la foto del
    stock actual. Lanza `ValueError` si ya hay uno abierto, si la categoría no
    es de la empresa o si no hay productos que contar."""
    from django.db import IntegrityError, transaction
    from .models import ConteoFisico, ConteoFisicoLinea, Product

    if categoria is not None and categoria.empresa_id != empresa.pk:
        raise ValueError('La categoría no pertenece a esta empresa.')
    productos = Product.objects.filter(empresa=empresa)
    if categoria is not None:
        productos = productos.filter(categoria=categoria)
    productos = list(productos.order_by('nombre'))
    if not productos:
        raise ValueError('No hay productos para contar con ese alcance.')

    try:
        with transaction.atomic():
            if conteo_abierto(empresa) is not None:
                raise ValueError('Ya hay un conteo abierto en esta empresa.')
            conteo = ConteoFisico.objects.create(
                empresa=empresa, creado_por=usuario,
                alcance=ConteoFisico.Alcance.CATEGORIA if categoria else ConteoFisico.Alcance.GENERAL,
                categoria=categoria, observaciones=(observaciones or '').strip(),
            )
            lineas = []
            for p in productos:
                pe = p.disponibilidad_en(empresa)  # solo lectura
                lineas.append(ConteoFisicoLinea(
                    conteo=conteo, producto=p, stock_sistema=pe.stock,
                    costo_unitario=pe.costo_promedio or pe.precio_compra or Decimal('0'),
                ))
            ConteoFisicoLinea.objects.bulk_create(lineas)
            return conteo
    except IntegrityError:
        raise ValueError('Ya hay un conteo abierto en esta empresa.')


def _conteo_abierto_bloqueado(conteo, empresa):
    from .models import ConteoFisico
    c = ConteoFisico.objects.select_for_update().get(pk=conteo.pk)
    if c.empresa_id != empresa.pk:
        raise ValueError('Este conteo no pertenece a tu empresa.')
    if c.estado != ConteoFisico.Estado.ABIERTO:
        raise ValueError(f'Este conteo ya fue cerrado (estado: {c.get_estado_display()}).')
    return c


def registrar_cantidades(conteo, empresa, cantidades):
    """Guarda las cantidades contadas. `cantidades` = {linea_id: valor}; un
    valor vacío se ignora. Todo o nada: cantidad ≥ 0, de una línea de este
    conteo. Devuelve cuántas líneas se guardaron."""
    from django.db import transaction

    parsed = {}
    for linea_id, valor in cantidades.items():
        valor = ('' if valor is None else str(valor)).strip()
        if valor == '':
            continue
        parsed[int(linea_id)] = valor

    with transaction.atomic():
        c = _conteo_abierto_bloqueado(conteo, empresa)
        lineas = {l.pk: l for l in c.lineas.select_for_update().select_related('producto').filter(pk__in=parsed)}
        if len(lineas) != len(parsed):
            raise ValueError('Alguna línea no pertenece a este conteo.')
        for pk, valor in parsed.items():
            l = lineas[pk]
            cantidad = cantidad_decimal(valor, l.producto.unidad_medida)
            if cantidad < 0:
                raise ValueError('Las cantidades no pueden ser negativas.')
            l.cantidad_contada = cantidad
            l.en_reconteo = False
            l.save(update_fields=['cantidad_contada', 'en_reconteo'])
        return len(parsed)


def marcar_recontar(conteo, empresa, linea_id=None):
    """Manda a recontar una línea (`linea_id`) o, sin id, todas las contadas
    con diferencia. Guarda el conteo previo y deja la línea sin contar."""
    from django.db import transaction
    from django.db.models import F

    with transaction.atomic():
        c = _conteo_abierto_bloqueado(conteo, empresa)
        lineas = c.lineas.select_for_update().filter(cantidad_contada__isnull=False)
        if linea_id is not None:
            lineas = lineas.filter(pk=linea_id)
        else:
            lineas = lineas.exclude(cantidad_contada=F('stock_sistema'))
        lineas = list(lineas)
        for l in lineas:
            l.cantidad_anterior = l.cantidad_contada
            l.cantidad_contada = None
            l.en_reconteo = True
            l.save(update_fields=['cantidad_anterior', 'cantidad_contada', 'en_reconteo'])
        if not lineas:
            raise ValueError('No hay líneas para recontar.')
        return len(lineas)


def aprobar_conteo(conteo, usuario, empresa):
    """Aprueba el conteo: el stock de cada línea contada pasa a lo contado.
    Rechaza (sin cambiar nada) si hay líneas en reconteo sin recontar, si no
    se contó nada, o si el stock vivo de alguna línea ya no coincide con la
    foto del inicio. Doble aprobación: la segunda lanza `ValueError`."""
    from django.db import transaction
    from django.utils import timezone
    from .models import ConteoFisico, ConteoFisicoLinea

    with transaction.atomic():
        c = _conteo_abierto_bloqueado(conteo, empresa)
        lineas = list(c.lineas.select_related('producto').select_for_update())
        if any(l.en_reconteo and l.cantidad_contada is None for l in lineas):
            raise ValueError('Hay productos en reconteo sin una nueva cantidad.')
        contadas = [l for l in lineas if l.cantidad_contada is not None]
        if not contadas:
            raise ValueError('No se ha contado ningún producto.')

        cambios = []
        for l in contadas:
            pe = l.producto.para_empresa(empresa)
            pe = type(pe).objects.select_for_update().get(pk=pe.pk)
            if pe.stock != l.stock_sistema:
                raise ValueError(
                    f'El stock de "{l.producto.nombre}" cambió durante el conteo '
                    f'(inicio: {l.stock_sistema}, ahora: {pe.stock}). Recuéntalo o cancela el conteo.'
                )
            cambios.append((l, pe))

        for l, pe in cambios:
            dif = l.cantidad_contada - l.stock_sistema
            l.diferencia = dif
            l.valor_diferencia = (Decimal(dif) * l.costo_unitario).quantize(Decimal('0.01'))
            l.cuenta_destino = (
                ConteoFisicoLinea.CUENTA_FALTANTE if dif < 0
                else ConteoFisicoLinea.CUENTA_SOBRANTE if dif > 0 else ''
            )
            l.save(update_fields=['diferencia', 'valor_diferencia', 'cuenta_destino'])
            if dif != 0:
                pe.stock = l.cantidad_contada
                pe.save(update_fields=['stock'])
                registrar_movimiento_pe(
                    pe, dif, 'conteo', usuario=usuario, documento=f'CF-{c.pk:05d}',
                    detalle='Diferencia aprobada en conteo físico', clave=f'conteo:{c.pk}:{l.pk}',
                )

        c.estado = ConteoFisico.Estado.APROBADO
        c.resuelto_por = usuario
        c.fecha_cierre = timezone.now()
        c.save(update_fields=['estado', 'resuelto_por', 'fecha_cierre'])
        return c


def cancelar_conteo(conteo, usuario, empresa):
    """Cancela un conteo abierto sin tocar el stock."""
    from django.db import transaction
    from django.utils import timezone
    from .models import ConteoFisico

    with transaction.atomic():
        c = _conteo_abierto_bloqueado(conteo, empresa)
        c.estado = ConteoFisico.Estado.CANCELADO
        c.resuelto_por = usuario
        c.fecha_cierre = timezone.now()
        c.save(update_fields=['estado', 'resuelto_por', 'fecha_cierre'])
        return c


# ---------------------------------------------------------------------------
# Historial de movimientos (kardex) y ajustes manuales de inventario
#
# Todo cambio de stock debe dejar UNA fila en `MovimientoInventario`
# (solo inserción). `registrar_movimiento` es idempotente por `clave`: el
# mismo hecho (p. ej. "venta 12, ítem 40") nunca se registra dos veces.
# Los ajustes manuales viven en `crear_ajuste`; el resto de flujos
# (compras, ventas, traslados, conteo…) solo registran su movimiento con
# `registrar_movimiento_pe` después de haber cambiado el stock.
# ---------------------------------------------------------------------------

def registrar_movimiento(empresa, producto, origen, delta, stock_anterior, stock_posterior, *,
                         costo=0, documento='', detalle='', usuario=None, ajuste=None, clave='',
                         bodega=None, estricta=False, costo_promedio=None, permitir_negativo=False):
    """Inserta el movimiento en el historial Y reparte el cambio entre las
    bodegas (ver `inventory.bodegas.aplicar_delta`). No toca el stock total:
    eso ya lo hizo quien llama. No hace nada si `delta` es 0 o si ya existe un
    movimiento con la misma `clave` en la empresa (devuelve el existente).

    `bodega`: bodega donde entra (o preferida de donde sale); con `estricta`
    solo se usa esa bodega. Una salida que se reparte entre varias bodegas
    genera una fila por bodega (la suma de sus cantidades es `delta`)."""
    from django.db.models import Q
    from . import bodegas as bodegas_services
    from .models import MovimientoInventario

    if not delta:
        return None
    if clave:
        previo = (MovimientoInventario.objects.filter(empresa=empresa)
                  .filter(Q(clave=clave) | Q(clave__startswith=f'{clave}#')).order_by('id').first())
        if previo is not None:
            return previo
    partes = bodegas_services.aplicar_delta(
        empresa, producto, Decimal(delta), Decimal(stock_anterior), bodega=bodega, estricta=estricta, permitir_negativo=permitir_negativo)
    costo = Decimal(costo or 0).quantize(Decimal('0.01'))
    filas, total = [], Decimal(stock_anterior)
    for i, (b, parte, antes_b, despues_b) in enumerate(partes):
        filas.append(MovimientoInventario.objects.create(
            empresa=empresa, producto=producto, origen=origen, cantidad=parte,
            stock_anterior=total, stock_posterior=total + parte, costo_unitario=costo,
            bodega=b, bodega_stock_anterior=antes_b, bodega_stock_posterior=despues_b,
            documento=(documento or '')[:60], detalle=(detalle or '')[:255], usuario=usuario,
            ajuste=ajuste if i == 0 else None,
            clave=clave if len(partes) == 1 else (f'{clave}#{b.pk}' if clave else ''),
            costo_promedio_posterior=(None if costo_promedio is None
                                      else Decimal(costo_promedio).quantize(Decimal('0.01'))),
        ))
        total += parte
    return filas[0]


def registrar_movimiento_pe(pe, delta, origen, *, usuario=None, **kwargs):
    """Registra el movimiento de un cambio de stock YA aplicado y guardado en
    `pe` (`ProductoEmpresa`): el stock anterior es `pe.stock - delta`. El costo
    por defecto es el costo promedio vigente."""
    kwargs.setdefault('costo', pe.costo_promedio)
    kwargs.setdefault('costo_promedio', pe.costo_promedio)
    return registrar_movimiento(
        pe.empresa, pe.producto, origen, delta, pe.stock - delta, pe.stock, usuario=usuario, **kwargs,
    )


def registrar_movimiento_tras_update(pe_pk, delta, origen, **kwargs):
    """Igual que `registrar_movimiento_pe`, para stock cambiado con
    `.update(stock=F(...))` (que no refresca el objeto): relee el stock real."""
    from .models import ProductoEmpresa
    pe = ProductoEmpresa.objects.select_related('producto', 'empresa').get(pk=pe_pk)
    return registrar_movimiento_pe(pe, delta, origen, **kwargs)


MOTIVOS_SOLO_AUMENTO = ('devolucion_cliente', 'saldo_inicial', 'sobrante')
MOTIVOS_SOLO_REDUCCION = ('devolucion_proveedor', 'faltante', 'dano', 'vencimiento', 'perdida',
                          'uso_interno', 'muestra')


def _siguiente_numero_ajuste(empresa):
    from .consecutivos import asignar_numero

    return asignar_numero(empresa, 'ajuste')


def crear_ajuste(empresa, usuario, producto, tipo, cantidad, motivo, *,
                 observaciones='', costo_unitario=None, referencia='', bodega=None):
    """Registra un ajuste manual de existencias de `producto` en `empresa` y
    actualiza el stock en la misma transacción. Devuelve `(ajuste, creado)`;
    `creado` es False si `referencia` ya se había registrado (doble clic /
    reenvío del formulario) — en ese caso no se vuelve a tocar el stock.

    Reglas (todas validadas aquí, no solo en el formulario): el producto debe
    estar habilitado y activo en `empresa`; no se permite durante un conteo
    físico abierto; la cantidad es un entero positivo (en una CORRECCION es el
    stock real final, 0 o más); el stock nunca queda negativo; el motivo debe
    ser coherente con el sentido del ajuste; el ajuste afecta UNA bodega de la
    empresa (`bodega`, por defecto la principal): ahí se valida que no quede
    negativa y, en una CORRECCION, `cantidad` es el stock real de esa bodega;
    con motivo "Otro" las
    observaciones son obligatorias; la ENTRADA recalcula el costo promedio
    ponderado con el costo indicado. Lanza `ValueError` sin dejar nada a medias."""
    from django.db import transaction
    from .models import AjusteInventario as A, ProductoEmpresa

    if not producto.inventariable:
        raise ValueError('Un servicio no admite ajustes de existencias.')
    Tipo, Motivo = A.Tipo, A.Motivo
    if tipo not in Tipo.values:
        raise ValueError('Tipo de ajuste inválido.')
    if motivo not in Motivo.values:
        raise ValueError('Elige el motivo del ajuste.')
    cantidad = cantidad_decimal(cantidad, producto.unidad_medida)
    if tipo == Tipo.CORRECCION:
        if cantidad < 0:
            raise ValueError('El stock real no puede ser negativo.')
    elif cantidad <= 0:
        raise ValueError('La cantidad debe ser mayor que cero.')
    observaciones = (observaciones or '').strip()
    if motivo == Motivo.OTRO and not observaciones:
        raise ValueError('Con el motivo "Otro" debes explicar el ajuste en las observaciones.')
    sube = tipo in (Tipo.ENTRADA, Tipo.AUMENTO)
    baja = tipo in (Tipo.SALIDA, Tipo.DISMINUCION)
    if sube and motivo in MOTIVOS_SOLO_REDUCCION:
        raise ValueError(f'El motivo "{Motivo(motivo).label}" corresponde a una salida o disminución.')
    if baja and motivo in MOTIVOS_SOLO_AUMENTO:
        raise ValueError(f'El motivo "{Motivo(motivo).label}" corresponde a una entrada o aumento.')
    if tipo == Tipo.ENTRADA and costo_unitario is not None:
        try:
            costo_unitario = Decimal(str(costo_unitario))
        except Exception:
            raise ValueError('El costo unitario no es válido.')
        if costo_unitario < 0:
            raise ValueError('El costo unitario no puede ser negativo.')
    referencia = (referencia or '').strip()[:40]

    if conteo_abierto(empresa) is not None:
        raise ValueError('Hay un conteo físico abierto en esta empresa: ciérralo antes de ajustar existencias.')

    from . import bodegas as bodegas_services

    with transaction.atomic():
        if referencia:
            previo = A.objects.filter(empresa=empresa, referencia=referencia).first()
            if previo is not None:
                return previo, False

        pe = (ProductoEmpresa.objects.select_for_update().select_related('producto', 'empresa')
              .filter(producto=producto, empresa=empresa, activo=True).first())
        if pe is None:
            raise ValueError('El producto no está habilitado (o está archivado) en esta empresa.')

        if bodega is None:
            bodega = bodegas_services.principal_de(empresa, usuario)
        if bodega.empresa_id != empresa.pk:
            raise ValueError('La bodega no pertenece a esta empresa.')
        if not bodega.activa:
            raise ValueError(f'La bodega "{bodega.nombre}" está desactivada.')

        total = Decimal(pe.stock)                       # stock total del producto en la empresa
        filas = bodegas_services.conciliar_producto(empresa, producto, total)
        anterior = filas[bodega.pk].stock if bodega.pk in filas else 0   # stock EN la bodega
        costo_anterior = pe.costo_promedio or Decimal('0')
        if tipo == Tipo.ENTRADA:
            costo = costo_anterior if costo_unitario is None else costo_unitario
            nuevo = anterior + cantidad
            pe.costo_promedio = (
                ((Decimal(total) * costo_anterior) + (Decimal(cantidad) * costo)) / (total + cantidad)
            ).quantize(Decimal('0.01'))
        elif tipo == Tipo.AUMENTO:
            costo, nuevo = costo_anterior, anterior + cantidad
        elif baja:
            costo, nuevo = costo_anterior, anterior - cantidad
            if nuevo < 0:
                raise ValueError(
                    f'Stock insuficiente en la bodega "{bodega.nombre}": hay {anterior} unidad(es) de '
                    f'"{producto.nombre}" y se intentaron descontar {cantidad}.'
                )
        else:  # CORRECCION
            costo, nuevo = costo_anterior, cantidad
            if nuevo == anterior:
                raise ValueError(f'El stock real de "{bodega.nombre}" ya es {anterior}: no hay nada que corregir.')

        delta = nuevo - anterior
        pe.stock = total + delta
        pe.save(update_fields=['stock', 'costo_promedio'] if tipo == Tipo.ENTRADA else ['stock'])

        ajuste = A.objects.create(
            empresa=empresa, numero=_siguiente_numero_ajuste(empresa), producto=producto, tipo=tipo,
            motivo=motivo, cantidad=cantidad, stock_anterior=anterior, stock_posterior=nuevo,
            costo_unitario=costo, observaciones=observaciones, usuario=usuario, referencia=referencia,
            bodega=bodega,
        )
        registrar_movimiento(
            empresa, producto, 'ajuste', delta, total, total + delta, costo=costo,
            documento=ajuste.codigo, detalle=f'{ajuste.get_tipo_display()} · {ajuste.get_motivo_display()}',
            usuario=usuario, ajuste=ajuste, clave=f'ajuste:{ajuste.pk}', bodega=bodega, estricta=True,
            costo_promedio=pe.costo_promedio,
        )
        return ajuste, True

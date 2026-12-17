"""
Lógica de negocio de la app cashregister (Caja) que se comparte entre
`views.py` y otras apps (Ventas, Servicio Técnico) que necesitan
integrarse con caja sin duplicar reglas.

Todo lo que dependa únicamente del propio modelo vive en `models.py`
(ej. `CashSession.ventas_del_periodo`); lo que orquesta varios modelos
o requiere una transacción (registrar una venta en caja, cerrarla)
vive aquí, siguiendo el mismo criterio que separa `Sale` de
`sales.views` en el resto del proyecto.

Auditoría de arquitectura multiempresa: `caja_abierta_de` ahora exige
`empresa` explícito (no es opcional): aunque `usuario` ya acota
correctamente por sí solo hoy (un usuario pertenece a una sola
empresa), exigir el parámetro evita que a futuro -cuando un mismo
usuario pueda pertenecer a más de una empresa- alguien reintroduzca
esta función sin el filtro por accidente.
"""

from decimal import Decimal

from django.db import transaction
from django.db.models import Count, Q, Sum
from django.utils import timezone

from .models import CashMovement, CashSession
from .daily import fecha_operacion, expirar_sesiones, sesion_vigente, validar_sesion_actual, autorizar_usuario


# ===================== Consulta =====================

def caja_abierta_de(usuario, empresa):
    """Sesión de caja abierta del usuario dado, dentro de la empresa
    dada, o None."""
    if empresa is None or not getattr(usuario, 'is_authenticated', False):
        return None
    try:
        autorizar_usuario(usuario, empresa)
    except ValueError:
        return None
    expirar_sesiones(empresa, usuario)
    qs = CashSession.objects.filter(
        usuario=usuario, empresa=empresa, estado=CashSession.Estado.ABIERTA,
        business_date=fecha_operacion(empresa),
    )
    if transaction.get_connection().in_atomic_block:
        qs = qs.select_for_update()
    return qs.first()


def caja_abierta_para_operador(usuario, empresa):
    """Caja abierta del mismo local que el usuario está autorizado a operar.

    Se usa solo para cobros de cuentas de salón: un mesero autorizado no
    necesita ser el titular de la sesión, pero sí debe figurar como operador
    de la caja configurada. El POS normal conserva caja_abierta_de().
    """
    if empresa is None or not getattr(usuario, 'is_authenticated', False):
        return None
    expirar_sesiones(empresa, usuario)
    qs = CashSession.objects.filter(
        empresa=empresa, estado=CashSession.Estado.ABIERTA,
        business_date=fecha_operacion(empresa),
    ).filter(
        Q(caja__activa=True) & (
            Q(usuario=usuario) | Q(caja__responsable=usuario) | Q(caja__operadores=usuario)
        )
        | Q(caja__isnull=True, usuario=usuario)
    ).distinct()
    if transaction.get_connection().in_atomic_block:
        qs = qs.select_for_update()
    return qs.order_by('-fecha_apertura', '-pk').first()


# ===================== Resumen de movimientos =====================

def calcular_resumen_movimientos(sesion):
    """Saldo inicial, total ingresos, total egresos y saldo actual de
    una sesión de caja, a partir de sus movimientos.

    Única fuente de verdad para este cálculo: la usa tanto el detalle
    "en vivo" de una caja abierta (`views.session_detail`,
    `views.movement_list`) como el cierre (`cerrar_caja`,
    `generar_datos_cierre`), para que nunca puedan quedar desajustados.
    Clasifica cada movimiento con `CashMovement.TIPOS_QUE_SUMAN` /
    `TIPOS_QUE_RESTAN` (definidos en el modelo, no aquí).
    """
    movimientos = list(sesion.movimientos.all())
    total_ingresos = sum(
        (m.valor for m in movimientos if m.tipo in CashMovement.TIPOS_QUE_SUMAN), Decimal('0'),
    )
    total_egresos = sum(
        (m.valor for m in movimientos if m.tipo in CashMovement.TIPOS_QUE_RESTAN), Decimal('0'),
    )
    saldo_actual = sesion.saldo_inicial + total_ingresos - total_egresos
    resumen = {
        'saldo_inicial': sesion.saldo_inicial,
        'total_ingresos': total_ingresos,
        'total_egresos': total_egresos,
        'saldo_actual': saldo_actual,
    }
    return resumen, movimientos


# ===================== Integración con Ventas =====================
#
# Estas dos funciones son el único punto de integración entre Ventas
# (y Servicio Técnico, que genera ventas al facturar una reparación)
# y Caja. Se llaman explícitamente desde `sales.views.sale_create`,
# `repairs.models.RepairOrder.facturar` y `sales.views.sale_void` -no
# se usan señales- para mantener el mismo estilo explícito que ya usa
# el proyecto en operaciones sensibles (ej. `Sale.asignar_numero_factura`
# se invoca a mano, no automáticamente).

def registrar_venta_en_caja(venta, *, usuario_caja=None):
    """Si la venta tuvo una porción pagada en efectivo, registra un
    CashMovement de ingreso por esa porción (no necesariamente el total
    de la venta: ver pagos mixtos) en `venta.sesion_caja`, para que se
    sume automáticamente al saldo de esa caja.

    Debe llamarse después de `venta.recalcular()` y de crear sus
    `SalePayment` (ver `sales.views.sale_create`), para que la porción
    en efectivo quede calculada con el total definitivo (con IVA y
    descuentos ya aplicados). No hace nada -de forma silenciosa- si:
    - la venta no tuvo ninguna línea de pago en efectivo (transferencia,
      tarjeta, Nequi y Daviplata no mueven efectivo; solo se listan en
      el cierre a través de `CashSession.ventas_del_periodo`),
    - la venta no quedó completada,
    - la venta no tiene `sesion_caja` asignada (solo ventas antiguas,
      creadas antes de exigir caja abierta al vender; ver
      `sales.views.sale_create` y `repairs.models.RepairOrder.facturar`),
    - ya existe un movimiento de caja para esta venta (evita duplicar
      si la función llegara a invocarse más de una vez).

    Devuelve el CashMovement creado, o None si no aplicó ninguno.
    """
    from sales.models import Sale

    if venta.estado != Sale.Estado.COMPLETADA:
        return None
    if not venta.vendedor_id:
        return None

    with transaction.atomic():
        if usuario_caja is None:
            validar_sesion_actual(venta.sesion_caja, venta.vendedor, venta.empresa)
        else:
            sesion = venta.sesion_caja
            if sesion is None or sesion.caja_id is None or not sesion.caja.permite(usuario_caja):
                raise ValueError('No tienes autorización para operar esta caja.')
            validar_sesion_actual(sesion, sesion.usuario, venta.empresa)
    monto_efectivo = venta.monto_pagado_con('efectivo')
    if monto_efectivo <= 0:
        return None

    sesion = venta.sesion_caja
    if sesion is None:
        return None

    ya_registrada = CashMovement.objects.filter(
        venta_relacionada=venta, origen=CashMovement.Origen.VENTA,
    ).exists()
    if ya_registrada:
        return None

    descripcion = (
        f'Venta en efectivo {venta.numero} - {venta.cliente.nombre_completo}.'
        if not venta.es_pago_mixto else
        f'Venta {venta.numero} (pago mixto) - {venta.cliente.nombre_completo}: '
        f'porción en efectivo.'
    )

    return CashMovement.objects.create(
        sesion=sesion,
        usuario=usuario_caja or venta.vendedor,
        tipo=CashMovement.Tipo.INGRESO,
        concepto=f'Venta {venta.numero}',
        descripcion=descripcion,
        valor=monto_efectivo,
        origen=CashMovement.Origen.VENTA,
        venta_relacionada=venta,
    )


def reversar_venta_en_caja(venta):
    """Compensa el movimiento automático de una venta en efectivo que
    se acaba de anular (ver `sales.views.sale_void`), registrando un
    ajuste negativo por el mismo valor en la misma caja.

    No borra el movimiento original -se conserva la trazabilidad,
    igual que el resto del historial auditado del ERP- y no hace nada
    si la venta no tenía movimiento asociado, si la caja donde se
    registró ya está cerrada (el saldo final de una caja cerrada no se
    vuelve a tocar) o si ya se había reversado antes.
    """
    movimiento = CashMovement.objects.filter(
        venta_relacionada=venta, origen=CashMovement.Origen.VENTA,
        tipo=CashMovement.Tipo.INGRESO,
    ).first()
    if movimiento is None:
        return None
    expirar_sesiones(movimiento.sesion.empresa)
    movimiento.sesion.refresh_from_db()
    if not sesion_vigente(movimiento.sesion):
        return None

    # Se reversa el NETO que la venta dejó en esa caja (ingresos - ajustes
    # negativos), no solo el primer movimiento: un cambio de forma de pago
    # (sales.pagos) puede haber añadido ingresos/ajustes. Si ya se reversó,
    # el neto es 0 y no se repite.
    movimientos = CashMovement.objects.filter(
        sesion=movimiento.sesion, venta_relacionada=venta, origen=CashMovement.Origen.VENTA)
    neto = (
        (movimientos.filter(tipo=CashMovement.Tipo.INGRESO).aggregate(s=Sum('valor'))['s'] or 0)
        - (movimientos.filter(tipo=CashMovement.Tipo.AJUSTE_NEGATIVO).aggregate(s=Sum('valor'))['s'] or 0)
    )
    if neto <= 0:
        return None

    return CashMovement.objects.create(
        sesion=movimiento.sesion,
        usuario=movimiento.usuario,
        tipo=CashMovement.Tipo.AJUSTE_NEGATIVO,
        concepto=f'Anulación venta {venta.numero}',
        descripcion=f'Reverso automático por anulación de la venta {venta.numero}.',
        valor=neto,
        origen=CashMovement.Origen.VENTA,
        venta_relacionada=venta,
    )


# ===================== Integración con Compras =====================
#
# Contraparte de `registrar_venta_en_caja` para el módulo `purchases`
# (Fase 2 del módulo de Compras): una compra de contado resta de la
# caja en vez de sumar. Se llama explícitamente desde
# `purchases.services.confirmar_compra` (nunca por señales, mismo
# estilo que el resto de integraciones de este archivo).

def registrar_compra_en_caja(compra, usuario=None):
    """Si la compra se pagó de contado, registra un CashMovement de
    egreso por su total en `compra.sesion_caja` para que se reste
    automáticamente del saldo de esa caja.

    Debe llamarse después de `compra.recalcular()`, para que el
    movimiento quede con el total definitivo. No hace nada -de forma
    silenciosa- si:
    - la forma de pago no es contado (una compra a crédito no mueve
      caja, ver `purchases.models.CuentaPorPagar`),
    - la compra no quedó confirmada,
    - la compra no tiene `sesion_caja` asignada,
    - ya existe un movimiento de caja para esta compra (evita duplicar
      si la función llegara a invocarse más de una vez).

    Devuelve el CashMovement creado, o None si no aplicó ninguno.
    """
    from purchases.models import Compra

    if compra.forma_pago != Compra.FormaPago.CONTADO:
        return None
    if compra.estado != Compra.Estado.CONFIRMADA:
        return None

    usuario = usuario or compra.creado_por
    with transaction.atomic():
        sesion = validar_sesion_actual(compra.sesion_caja, usuario, compra.empresa)

    ya_registrado = CashMovement.objects.filter(
        compra_relacionada=compra, origen=CashMovement.Origen.COMPRA,
    ).exists()
    if ya_registrado:
        return None

    return CashMovement.objects.create(
        sesion=sesion,
        usuario=usuario,
        tipo=CashMovement.Tipo.EGRESO,
        concepto=f'Compra {compra.numero}',
        descripcion=f'Compra de contado {compra.numero} - {compra.proveedor}.',
        valor=compra.total,
        origen=CashMovement.Origen.COMPRA,
        compra_relacionada=compra,
    )


# ===================== Cierre de caja =====================

def calcular_ventas_por_metodo(sesion):
    """Ventas completadas del período, agrupadas por método de pago real.

    Se agrupa por `SalePayment` (no por `Sale.metodo_pago`) para que una
    venta con pago mixto (ej. mitad efectivo, mitad tarjeta) aparezca
    repartida en sus dos filas correspondientes, en vez de aparecer
    entera bajo un único método o perderse bajo un genérico "Pago mixto".
    Ventas anteriores a los pagos mixtos tienen exactamente una línea de
    pago (ver migración de backfill 0014 de `sales`), así que el
    resultado no cambia para ellas.

    Devuelve (filas, total_general): cada fila trae el método, su
    nombre para mostrar, el total vendido con ese método y la cantidad
    de ventas que lo usaron.
    """
    from sales.models import SalePayment

    agrupado = (
        SalePayment.objects
        .filter(venta__in=sesion.ventas_del_periodo())
        .values('metodo_pago_id', 'metodo_pago__nombre', 'metodo_pago__codigo', 'metodo_pago__tercero_convenio_id')
        .order_by('metodo_pago__orden', 'metodo_pago__nombre')
        .annotate(total=Sum('valor'), cantidad=Count('id'))
    )
    filas = [
        {
            'metodo_pago': fila['metodo_pago_id'],
            'metodo_pago_display': fila['metodo_pago__nombre'],
            'metodo_pago_codigo': fila['metodo_pago__codigo'],
            'es_convenio': bool(fila['metodo_pago__tercero_convenio_id']),
            'total': fila['total'] or Decimal('0'),
            'cantidad': fila['cantidad'],
        }
        for fila in agrupado
    ]
    total_general = sum((fila['total'] for fila in filas), Decimal('0'))
    return filas, total_general


def generar_datos_cierre(sesion):
    """Arma toda la información del cierre de una sesión de caja:
    saldo inicial, ventas por método de pago, gastos, otros ingresos,
    saldo final y los listados completos de ventas y movimientos.

    La usan la pantalla de cierre, la exportación a PDF y el ticket
    térmico, para no recalcular estos datos de forma distinta en cada
    salida (ver `pdf.py` y las vistas `session_close_pdf` /
    `session_close_ticket`).
    """
    resumen, movimientos = calcular_resumen_movimientos(sesion)
    ventas_por_metodo, total_ventas = calcular_ventas_por_metodo(sesion)
    ventas = list(sesion.ventas_del_periodo())

    gastos = [m for m in movimientos if m.tipo == CashMovement.Tipo.GASTO]
    total_gastos = sum((m.valor for m in gastos), Decimal('0'))

    # "Otros ingresos": movimientos manuales que suman al saldo pero no
    # provienen de una venta (ingreso, consignación, ajuste positivo).
    otros_ingresos = [
        m for m in movimientos
        if m.tipo in CashMovement.TIPOS_QUE_SUMAN and m.origen != CashMovement.Origen.VENTA
    ]
    total_otros_ingresos = sum((m.valor for m in otros_ingresos), Decimal('0'))

    # Egresos que no son "gasto" (retiros, ajustes negativos, etc.),
    # incluyendo los reversos automáticos de ventas anuladas.
    otros_egresos = [
        m for m in movimientos
        if m.tipo in CashMovement.TIPOS_QUE_RESTAN and m.tipo != CashMovement.Tipo.GASTO
    ]
    total_otros_egresos = sum((m.valor for m in otros_egresos), Decimal('0'))

    return {
        'sesion': sesion,
        'saldo_inicial': resumen['saldo_inicial'],
        'ventas_por_metodo': ventas_por_metodo,
        'total_ventas': total_ventas,
        'ventas': ventas,
        'gastos': gastos,
        'total_gastos': total_gastos,
        'otros_ingresos': otros_ingresos,
        'total_otros_ingresos': total_otros_ingresos,
        'otros_egresos': otros_egresos,
        'total_otros_egresos': total_otros_egresos,
        'movimientos': movimientos,
        'total_ingresos_caja': resumen['total_ingresos'],
        'total_egresos_caja': resumen['total_egresos'],
        'saldo_final': sesion.saldo_final if sesion.estado == CashSession.Estado.CERRADA else resumen['saldo_actual'],
        'efectivo_esperado': sesion.efectivo_esperado,
        'efectivo_contado': sesion.efectivo_contado,
        'diferencia': sesion.diferencia,
        'movimientos_tesoreria': movimientos_tesoreria(sesion),
    }


def movimientos_tesoreria(sesion):
    from company.models import MovimientoMetodoPago
    return MovimientoMetodoPago.objects.filter(
        sesion_id=sesion.pk, metodo__company__empresa_id=sesion.empresa_id,
    ).select_related('metodo')


def cerrar_caja(sesion, cantidades, *, usuario, total_directo=None):
    """Cierra una sesión de caja: valida que siga abierta, calcula el
    saldo final a partir de sus movimientos, guarda `fecha_cierre` y
    `saldo_final`, cambia el estado a 'cerrada' y devuelve los datos
    completos del cierre (mismo formato que `generar_datos_cierre`).

    Usa `select_for_update` -igual que `Sale.asignar_numero_factura`-
    para que dos clics/solicitudes concurrentes sobre "Cerrar Caja" no
    generen dos cierres de la misma sesión. A partir de aquí la sesión
    ya no admite nuevos movimientos manuales (`views.movement_create`
    lo valida) ni nuevas ventas en efectivo (`registrar_venta_en_caja`
    solo encuentra cajas en estado 'abierta').

    Lanza ValueError si la sesión ya estaba cerrada.
    """
    from .denominations import calcular_arqueo
    motivo = 'Cierre manual con arqueo físico'
    if cantidades is None:
        from django.core.exceptions import ValidationError

        try:
            contado = CashSession._meta.get_field('efectivo_contado').clean(total_directo, sesion)
        except ValidationError as error:
            raise ValueError('Ingresa un total de efectivo válido.') from error
        if contado is None or contado < 0:
            raise ValueError('Ingresa un total de efectivo mayor o igual a cero.')
        cantidades = {}
        motivo = 'Cierre manual con total de efectivo ingresado'
    else:
        cantidades, contado = calcular_arqueo(cantidades)
    expirar_sesiones(sesion.empresa)
    with transaction.atomic():
        if sesion.arqueo_pendiente:
            autorizar_usuario(usuario, sesion.empresa, ('admin', 'vendedor', 'cajero'))
            cerrada = CashSession.objects.select_for_update().get(pk=sesion.pk, empresa=sesion.empresa)
            if cerrada.usuario_id != usuario.pk and not (
                usuario.is_superuser or usuario.rol_en(sesion.empresa) == 'admin'
            ):
                raise ValueError('No tienes permiso para registrar el arqueo de esta caja.')
            if not cerrada.arqueo_pendiente:
                raise ValueError('El cierre ya tiene un arqueo registrado.')
            cerrada.cierre_denominaciones = cantidades
            cerrada.efectivo_contado = contado
            cerrada.diferencia = contado - cerrada.efectivo_esperado
            cerrada._history_user = usuario
            cerrada._change_reason = 'Arqueo físico posterior al cierre automático'
            cerrada.save(update_fields=['cierre_denominaciones', 'efectivo_contado', 'diferencia'])
            return generar_datos_cierre(cerrada)
        sesion_bloqueada = validar_sesion_actual(
            sesion, usuario, sesion.empresa, roles=('admin', 'vendedor', 'cajero'), permitir_admin=True,
        )

        # Se fija fecha_cierre antes de generar el reporte para que el
        # rango de `ventas_del_periodo` (que usa fecha_cierre como
        # límite superior) coincida exactamente con el momento del
        # cierre, en vez de con el instante -ligeramente posterior- en
        # que terminan de sumarse los movimientos.
        sesion_bloqueada.fecha_cierre = timezone.now()
        datos = generar_datos_cierre(sesion_bloqueada)
        sesion_bloqueada.saldo_final = datos['saldo_final']
        sesion_bloqueada.estado = CashSession.Estado.CERRADA
        sesion_bloqueada.cierre_denominaciones = cantidades
        sesion_bloqueada.efectivo_esperado = datos['saldo_final']
        sesion_bloqueada.efectivo_contado = contado
        sesion_bloqueada.diferencia = contado - datos['saldo_final']
        sesion_bloqueada.motivo_cierre = motivo
        sesion_bloqueada._history_user = usuario
        sesion_bloqueada._change_reason = motivo
        sesion_bloqueada.save(update_fields=[
            'fecha_cierre', 'saldo_final', 'estado', 'cierre_denominaciones',
            'efectivo_esperado', 'efectivo_contado', 'diferencia', 'motivo_cierre',
        ])
        from .notificaciones import notificar_cierre

        transaction.on_commit(lambda: notificar_cierre(sesion_bloqueada.pk), robust=True)

    sesion.refresh_from_db()
    return generar_datos_cierre(sesion)

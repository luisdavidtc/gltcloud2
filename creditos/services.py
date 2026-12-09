"""Lógica de negocio del módulo Créditos (ventas a crédito = cuentas por cobrar).

Puntos de integración (todos explícitos, sin señales, igual que el resto
del ERP):

- Ventas:   `registrar_venta_financiada` la llama `sales.views.sale_create`
            dentro de su transacción; `anular_credito_de_venta` la llama
            `sales.views.sale_void`.
- Clientes: el saldo pendiente se suma al cupo utilizado del cliente
            (`ClienteEmpresa`, por empresa; se espeja en el campo heredado
            `Client.saldo_utilizado`, que todavía lee el POS) y se descuenta
            con cada abono.
- Caja:     el abono inicial en efectivo ya lo suma `registrar_venta_en_caja`
            (es un `SalePayment`); los abonos posteriores en efectivo crean
            un `CashMovement` de ingreso en la caja abierta de quien cobra.
- Cartera:  los abonos por otros métodos (transferencia, Nequi...) se
            acreditan al saldo de ese método (`company.tesoreria`).
"""

import datetime
import logging
from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from cashregister import services as cashregister_services
from cashregister.models import CashMovement
from company.models import Company, PaymentMethod
from core.modulos import empresa_tiene_modulo

from . import amortizacion

logger = logging.getLogger(__name__)

# Código del método de pago "de sistema" que representa el saldo financiado
# dentro de `SalePayment` (ya existe en el catálogo por defecto de cada empresa).
CODIGO_METODO_CREDITO = 'credito'
FORMAS_FINANCIADAS = ('credito', 'plan_separe')
NOMBRES = {'credito': 'Crédito', 'plan_separe': 'Plan separe'}
MAXIMO_ABONOS_INICIALES = 3
CODIGO_CLIENTE_MOSTRADOR = 'CF-000000'
CERO = Decimal('0')


def _dec(valor):
    try:
        return Decimal(str(valor))
    except Exception:
        return CERO


def metodo_sistema(empresa, codigo=CODIGO_METODO_CREDITO):
    """Método de pago interno que representa el saldo financiado en
    `SalePayment` (así `suma de pagos == total` sigue cumpliéndose y los
    reportes/cierre de caja existentes no cambian). Si la empresa no lo
    tiene se crea INACTIVO (no sale como botón en el POS); si ya existe se
    reutiliza tal cual, nunca se duplica."""
    company = Company.para_empresa(empresa)
    metodo = PaymentMethod.objects.filter(company=company, codigo=codigo).first()
    if metodo is None:
        metodo = PaymentMethod.objects.create(
            company=company, nombre=NOMBRES.get(codigo, codigo.title()), codigo=codigo,
            icono='📦', afecta_caja=False, activo=False, orden=900,
        )
    return metodo


# ------------------------------------------------------------------ cupo

def cupo_del_cliente(cliente, empresa):
    """(límite, utilizado) vigentes del cliente en `empresa`. El cupo real es
    el de `ClienteEmpresa`; si esa fila no tiene límite se usa el campo
    heredado de `Client`. Límite 0 = sin cupo configurado (no se valida)."""
    ce = cliente.para_empresa(empresa)
    if (ce.limite_credito or CERO) > 0:
        return ce.limite_credito, ce.saldo_utilizado or CERO
    return cliente.limite_credito or CERO, cliente.saldo_utilizado or CERO


def _ajustar_saldo_cliente(cliente, empresa, delta):
    """Suma `delta` (positivo o negativo) al saldo utilizado del cliente, en
    `ClienteEmpresa` y en el campo heredado de `Client`; nunca baja de 0."""
    from clients.models import Client, ClienteEmpresa

    ce = ClienteEmpresa.objects.select_for_update().get_or_create(cliente=cliente, empresa=empresa)[0]
    ce.saldo_utilizado = max(CERO, (ce.saldo_utilizado or CERO) + delta)
    ce.save(update_fields=['saldo_utilizado'])
    legado = Client.objects.select_for_update().get(pk=cliente.pk)
    legado.saldo_utilizado = max(CERO, (legado.saldo_utilizado or CERO) + delta)
    legado.save(update_fields=['saldo_utilizado'])
    cliente.saldo_utilizado = legado.saldo_utilizado


# ------------------------------------------------------------- crear crédito

def _leer_fecha_vencimiento(texto):
    texto = (texto or '').strip()
    if not texto:
        return None
    try:
        fecha = datetime.date.fromisoformat(texto)
    except ValueError:
        raise ValueError('La fecha de vencimiento no es válida.')
    if fecha < timezone.localdate():
        raise ValueError('La fecha de vencimiento no puede ser anterior a hoy.')
    return fecha


def registrar_venta_financiada(venta, empresa, usuario, post, forma='credito'):
    """Crea los pagos (abono inicial opcional + saldo financiado) y el
    `Credito` de una venta ya guardada y recalculada. Lanza ValueError con
    un mensaje claro si algo no cuadra. Debe correr dentro de la
    transacción de `sales.views.sale_create` (si falla, la venta completa
    se revierte: nunca queda una venta a crédito sin su cuenta por cobrar).

    `post` es el POST del formulario: `pago_metodo[]`/`pago_valor[]` son los
    abonos iniciales (cero a tres líneas) y `fecha_vencimiento` es opcional.
    """
    from sales.models import Sale, SalePayment

    from .models import Credito

    if forma not in FORMAS_FINANCIADAS:
        raise ValueError('Forma de pago inválida.')
    if not empresa_tiene_modulo(empresa, 'creditos'):
        raise ValueError('El módulo Créditos no está activo para tu empresa.')
    if Credito.objects.filter(venta=venta).exists():
        raise ValueError('Esta venta ya tiene una cuenta por cobrar registrada.')

    cliente = venta.cliente
    if cliente.documento == CODIGO_CLIENTE_MOSTRADOR:
        raise ValueError(
            'Para una venta a crédito debes seleccionar o registrar un cliente real, no Cliente Mostrador.'
        )

    ids = post.getlist('pago_metodo')
    valores = post.getlist('pago_valor')
    if len(ids) > MAXIMO_ABONOS_INICIALES:
        raise ValueError(f'No se pueden combinar más de {MAXIMO_ABONOS_INICIALES} métodos de pago.')
    if len(set(ids)) != len(ids):
        raise ValueError('No puedes usar el mismo método de pago dos veces en la misma venta.')
    metodos = {
        str(m.pk): m for m in PaymentMethod.objects.filter(pk__in=ids, company__empresa=empresa, activo=True)
    }
    lineas = []
    for i, mid in enumerate(ids):
        metodo = metodos.get(str(mid))
        if metodo is None or metodo.codigo in FORMAS_FINANCIADAS:
            raise ValueError('Método de pago inválido o inactivo.')
        valor = _dec(valores[i]) if i < len(valores) else CERO
        if valor <= 0:
            raise ValueError('Cada abono inicial debe tener un valor mayor a cero.')
        lineas.append((metodo, valor))

    abono = sum((v for _, v in lineas), CERO)
    saldo = venta.total - abono
    if saldo <= 0:
        raise ValueError(
            'El abono inicial cubre todo el total: usa el pago de contado en lugar de "Venta a crédito".'
        )
    vence = _leer_fecha_vencimiento(post.get('fecha_vencimiento'))

    if forma == 'credito':
        limite, usado = cupo_del_cliente(cliente, empresa)
        # Solo se valida cupo si el cliente tiene un límite configurado.
        if limite > 0 and (limite - usado) < saldo:
            raise ValueError(
                f'{cliente.nombre_completo} no tiene cupo de crédito suficiente. '
                f'Disponible: ${limite - usado:,.0f}, requerido: ${saldo:,.0f}.'
            )
        _ajustar_saldo_cliente(cliente, empresa, saldo)

    from sales.convenios import datos_convenio

    for metodo, valor in lineas:
        SalePayment.objects.create(
            venta=venta, metodo_pago=metodo, valor=valor,
            **datos_convenio(metodo, empresa, post, mixto=True),
        )
    SalePayment.objects.create(venta=venta, metodo_pago=metodo_sistema(empresa, forma), valor=saldo)

    venta.metodo_pago = Sale.MetodoPago.CREDITO if not lineas else Sale.MetodoPago.MIXTO
    venta.save(update_fields=['metodo_pago'])

    condiciones = leer_condiciones(post)          # None si el POS no pidió cuotas
    credito = Credito.objects.create(
        empresa=empresa, venta=venta, cliente=cliente, tipo=forma, valor_total=venta.total,
        abono_inicial=abono, saldo_pendiente=saldo, fecha_vencimiento=vence, creado_por=usuario,
    )
    _registrar_movimiento(
        credito, 'creacion', credito.valor_total, usuario,
        f'{NOMBRES.get(forma, forma)} de la venta {venta.numero}. Abono inicial: ${abono:,.0f}.', saldo,
    )
    if condiciones is not None:
        credito = configurar_plan(credito, usuario, condiciones)
    return credito


# ------------------------------------------------------------------ abonos

def registrar_abono(credito, usuario, metodo_id, valor, observaciones='', referencia='', tipo='abono'):
    """Registra un pago posterior sobre un crédito activo y actualiza, en la
    misma transacción: saldo y estado de la deuda, cupo del cliente y caja
    (efectivo) o saldo del método (otros medios).

    Idempotente: si llega dos veces la misma `referencia` (doble clic, F5 tras
    enviar), devuelve el abono ya registrado sin crear otro."""
    from .models import AbonoCredito, Credito

    empresa = credito.empresa
    referencia = (referencia or '').strip()[:40]
    valor = _dec(valor).quantize(Decimal('0.01'))
    with transaction.atomic():
        credito = Credito.objects.select_for_update().select_related('venta', 'cliente').get(
            pk=credito.pk, empresa=empresa,
        )
        if referencia:
            previo = AbonoCredito.objects.filter(credito=credito, referencia=referencia).first()
            if previo is not None:
                return previo
        if credito.estado != Credito.Estado.ACTIVO:
            raise ValueError('Este crédito ya no admite abonos.')
        if credito.numero_cuotas:
            liquidar_mora(credito, usuario)        # la mora causada hasta hoy se cobra antes de aplicar el pago
        if valor <= 0:
            raise ValueError('El valor del abono debe ser mayor a cero.')
        if valor > credito.saldo_pendiente:
            raise ValueError(f'El abono supera el saldo pendiente (${credito.saldo_pendiente:,.0f}).')
        metodo = None
        if str(metodo_id or '').isdigit():
            metodo = PaymentMethod.objects.filter(
                pk=metodo_id, company__empresa=empresa, activo=True,
            ).exclude(codigo__in=FORMAS_FINANCIADAS).first()
        if metodo is None:
            raise ValueError('Selecciona un método de pago válido.')

        sesion = None
        movimiento = None
        concepto = f'Abono crédito {credito.venta.numero}'
        detalle = f'Abono a la venta a crédito {credito.venta.numero} - {credito.cliente.nombre_completo}.'
        if metodo.codigo == 'efectivo' or metodo.afecta_caja:
            sesion = cashregister_services.caja_abierta_de(usuario, empresa)
            if sesion is None:
                raise ValueError('Debes abrir tu caja para recibir abonos en efectivo.')
            movimiento = CashMovement.objects.create(
                sesion=sesion, usuario=usuario, tipo=CashMovement.Tipo.INGRESO,
                concepto=concepto, descripcion=detalle, valor=valor,
            )
        else:
            from company import tesoreria
            try:
                with transaction.atomic():
                    tesoreria.registrar(
                        metodo, tesoreria.MovimientoMetodoPago.Tipo.INGRESO, valor,
                        f'{concepto} - {credito.cliente.nombre_completo}', usuario=usuario,
                    )
            except Exception:  # noqa: BLE001 — la contabilidad del método no debe tumbar el cobro
                logger.exception('No se pudo acreditar el abono %s al saldo de %s', credito.pk, metodo.nombre)

        nuevo_saldo = credito.saldo_pendiente - valor
        abono = AbonoCredito.objects.create(
            credito=credito, metodo_pago=metodo, valor=valor, observaciones=(observaciones or '')[:255],
            registrado_por=usuario, sesion_caja=sesion, movimiento_caja=movimiento,
            saldo_posterior=nuevo_saldo, referencia=referencia,
            tipo=tipo if tipo in dict(AbonoCredito.TipoPago.choices) else AbonoCredito.TipoPago.ABONO,
        )
        credito.saldo_pendiente = nuevo_saldo
        if nuevo_saldo <= 0:
            credito.saldo_pendiente = CERO
            credito.estado = Credito.Estado.PAGADO
        credito.save(update_fields=['saldo_pendiente', 'estado'])
        if credito.tipo == Credito.Tipo.CREDITO:
            _ajustar_saldo_cliente(credito.cliente, empresa, -valor)
        sincronizar_cuotas(credito)
    return abono


# ----------------------------------------------------------------- anulación

def anular_credito_de_venta(venta, empresa):
    """Cierra la cuenta por cobrar de una venta que se anula (la llama
    `sales.views.sale_void` dentro de su transacción). Devuelve el crédito
    anulado, o None si la venta no era a crédito.

    No se permite anular si ya se recibieron abonos posteriores: ese dinero
    entró a caja/tesorería y primero debe devolverse al cliente."""
    from .models import Credito

    credito = Credito.objects.select_for_update().filter(venta=venta, empresa=empresa).first()
    if credito is None or credito.estado == Credito.Estado.ANULADO:
        return None
    if credito.abonos.exists():
        raise ValueError(
            f'No se puede anular {venta.numero}: el crédito ya tiene abonos posteriores. '
            'Devuelve esos pagos al cliente antes de anular la venta.'
        )
    if credito.tipo == Credito.Tipo.CREDITO and credito.saldo_pendiente > 0:
        _ajustar_saldo_cliente(credito.cliente, empresa, -credito.saldo_pendiente)
    credito.estado = Credito.Estado.ANULADO
    credito.save(update_fields=['estado'])
    _registrar_movimiento(
        credito, 'anulacion', credito.saldo_pendiente, None,
        f'Crédito anulado junto con la venta {venta.numero}.', CERO,
    )
    return credito


# ======================================================================
# Plan de cuotas, mora, historial y cartera
# ======================================================================

def _registrar_movimiento(credito, tipo, valor, usuario, detalle, saldo_posterior=None):
    from .models import MovimientoCredito
    return MovimientoCredito.objects.create(
        credito=credito, tipo=tipo, valor=valor, usuario=usuario, detalle=detalle[:255],
        saldo_posterior=saldo_posterior,
    )


def _entero(texto, mensaje):
    texto = str(texto or '').strip()
    if not texto:
        return 0
    if not texto.isdigit():
        raise ValueError(mensaje)
    return int(texto)


def _decimal_estricto(texto, mensaje):
    texto = str(texto or '').strip().replace(',', '.')
    if not texto:
        return CERO
    try:
        return Decimal(texto)
    except Exception:  # noqa: BLE001
        raise ValueError(mensaje)


def leer_condiciones(post):
    """Lee del POST las condiciones de financiación en cuotas. Devuelve
    `None` si no se pidieron cuotas (crédito simple, como siempre), o un
    dict listo para `configurar_plan`. Lanza ValueError con mensaje claro."""
    n = _entero(post.get('numero_cuotas'), 'El número de cuotas debe ser un entero.')
    if n <= 0:
        return None
    periodicidad = (post.get('periodicidad') or '').strip()
    if periodicidad not in amortizacion.CODIGOS_PERIODICIDAD:
        raise ValueError('Selecciona la periodicidad de las cuotas (semanal, quincenal o mensual).')
    texto_fecha = (post.get('fecha_primera_cuota') or '').strip()
    if texto_fecha:
        try:
            primera = datetime.date.fromisoformat(texto_fecha)
        except ValueError:
            raise ValueError('La fecha de la primera cuota no es válida.')
    else:
        primera = amortizacion.fecha_cuota(timezone.localdate(), 1, periodicidad)
    return {
        'numero_cuotas': n,
        'periodicidad': periodicidad,
        'fecha_primera_cuota': primera,
        'tasa_interes': _decimal_estricto(post.get('tasa_interes'), 'La tasa de interés no es válida.'),
        'tasa_mora': _decimal_estricto(post.get('tasa_mora'), 'La tasa de mora no es válida.'),
        'dias_gracia': _entero(post.get('dias_gracia'), 'Los días de gracia deben ser un entero.'),
    }


def simular_plan(saldo, condiciones):
    """Vista previa (sin guardar) de la tabla de amortización."""
    return amortizacion.generar_plan(
        saldo, condiciones['numero_cuotas'], condiciones['periodicidad'],
        condiciones['tasa_interes'], condiciones['fecha_primera_cuota'],
    )


def configurar_plan(credito, usuario, condiciones):
    """Arma el plan de cuotas de un crédito activo que todavía no lo tiene y
    guarda las condiciones (interés, mora, gracia). Todo en una transacción.

    - Capital financiado = saldo pendiente del crédito en este momento.
    - El interés de financiación se suma al saldo pendiente y al cupo
      utilizado del cliente (si el crédito es de tipo Crédito).
    - Lo ya abonado hasta hoy queda registrado en `abonado_previo_plan` para
      que solo los pagos nuevos se apliquen a las cuotas."""
    from .models import Credito, CuotaCredito

    empresa = credito.empresa
    if condiciones is None:
        raise ValueError('Faltan las condiciones del plan de cuotas.')
    hoy = timezone.localdate()
    if condiciones['fecha_primera_cuota'] < hoy:
        raise ValueError('La fecha de la primera cuota no puede ser anterior a hoy.')
    if condiciones['tasa_mora'] < 0 or condiciones['tasa_mora'] > amortizacion.MAX_TASA:
        raise ValueError('La tasa de mora debe estar entre 0 y 100 % mensual.')
    if condiciones['dias_gracia'] > 60:
        raise ValueError('Los días de gracia no pueden superar 60.')

    with transaction.atomic():
        credito = Credito.objects.select_for_update().select_related('venta', 'cliente').get(
            pk=credito.pk, empresa=empresa,
        )
        if credito.estado != Credito.Estado.ACTIVO:
            raise ValueError('Solo se puede definir el plan de cuotas de un crédito activo.')
        if credito.numero_cuotas or credito.cuotas.exists():
            raise ValueError('Este crédito ya tiene un plan de cuotas.')
        principal = credito.saldo_pendiente
        if principal <= 0:
            raise ValueError('El crédito no tiene saldo por financiar.')

        filas = amortizacion.generar_plan(
            principal, condiciones['numero_cuotas'], condiciones['periodicidad'],
            condiciones['tasa_interes'], condiciones['fecha_primera_cuota'],
        )
        _, interes, total = amortizacion.totales(filas)
        if interes > 0 and credito.tipo == Credito.Tipo.CREDITO:
            limite, usado = cupo_del_cliente(credito.cliente, empresa)
            if limite > 0 and (limite - usado) < interes:
                raise ValueError(
                    f'{credito.cliente.nombre_completo} no tiene cupo para los intereses del plan. '
                    f'Disponible: ${limite - usado:,.0f}, intereses: ${interes:,.0f}.'
                )

        abonado_previo = credito.total_abonado
        CuotaCredito.objects.bulk_create([
            CuotaCredito(
                credito=credito, numero=f['numero'], fecha_vencimiento=f['fecha'], capital=f['capital'],
                interes=f['interes'], valor_cuota=f['valor_cuota'], saldo_capital=f['saldo_capital'],
            ) for f in filas
        ])
        credito.numero_cuotas = len(filas)
        credito.periodicidad = condiciones['periodicidad']
        credito.monto_financiado = principal
        credito.tasa_interes = condiciones['tasa_interes']
        credito.tasa_mora = condiciones['tasa_mora']
        credito.dias_gracia = condiciones['dias_gracia']
        credito.fecha_primera_cuota = filas[0]['fecha']
        credito.fecha_vencimiento = filas[0]['fecha']
        credito.abonado_previo_plan = abonado_previo
        credito.interes_total = (credito.interes_total or CERO) + interes
        credito.saldo_pendiente = principal + interes
        credito.save(update_fields=[
            'numero_cuotas', 'periodicidad', 'monto_financiado', 'tasa_interes', 'tasa_mora', 'dias_gracia',
            'fecha_primera_cuota', 'fecha_vencimiento', 'abonado_previo_plan', 'interes_total', 'saldo_pendiente',
        ])
        if interes > 0 and credito.tipo == Credito.Tipo.CREDITO:
            _ajustar_saldo_cliente(credito.cliente, empresa, interes)
        _registrar_movimiento(
            credito, 'plan', interes, usuario,
            f'Plan de {len(filas)} cuotas {credito.get_periodicidad_display().lower()}es sobre ${principal:,.0f} '
            f'(interés {condiciones["tasa_interes"]}% mensual; total a pagar ${total:,.0f}).',
            credito.saldo_pendiente,
        )
        sincronizar_cuotas(credito)
    return credito


def sincronizar_cuotas(credito):
    """Recalcula lo pagado de cada cuota y el próximo vencimiento del crédito.

    Fuente de verdad: lo abonado del crédito (`total_abonado`, que mueven
    abonos, reversos, notas e Ingresos) menos lo abonado antes del plan. Se
    aplica a la cuota más antigua primero (mora liquidada, interés y capital
    de cada cuota se pagan juntos, en ese orden). Idempotente y segura de
    llamar desde cualquier flujo; no hace nada si el crédito no tiene plan o
    está anulado."""
    if not credito.numero_cuotas or credito.estado == type(credito).Estado.ANULADO:
        return
    with transaction.atomic():
        cuotas = list(credito.cuotas.select_for_update().order_by('numero'))
        if not cuotas:
            return
        pagado = max(CERO, credito.total_abonado - (credito.abonado_previo_plan or CERO))
        hoy = timezone.localdate()
        cambiadas = []
        for c in cuotas:
            aplica = min(pagado, c.total_cuota)
            pagado -= aplica
            fecha_pago = (c.fecha_pago or hoy) if aplica >= c.total_cuota else None
            if c.valor_pagado != aplica or c.fecha_pago != fecha_pago:
                c.valor_pagado = aplica
                c.fecha_pago = fecha_pago
                cambiadas.append(c)
        if cambiadas:
            type(cuotas[0]).objects.bulk_update(cambiadas, ['valor_pagado', 'fecha_pago'])
        proxima = next((c for c in cuotas if c.saldo > 0), None)
        nueva = proxima.fecha_vencimiento if proxima else cuotas[-1].fecha_vencimiento
        if credito.fecha_vencimiento != nueva:
            credito.fecha_vencimiento = nueva
            credito.save(update_fields=['fecha_vencimiento'])


def mora_causada(cuota, credito, hasta=None):
    """Mora de una cuota desde su última liquidación hasta `hasta` (hoy por
    defecto). No guarda nada. Cero si no hay tasa, no está vencida, está
    dentro de los días de gracia o ya está pagada."""
    hasta = hasta or timezone.localdate()
    if (credito.tasa_mora or CERO) <= 0 or cuota.saldo <= 0:
        return CERO
    if hasta <= cuota.fecha_vencimiento + datetime.timedelta(days=credito.dias_gracia or 0):
        return CERO
    desde = max(cuota.fecha_vencimiento, cuota.mora_liquidada_hasta or cuota.fecha_vencimiento)
    return amortizacion.mora_de_cuota(cuota.base_mora, credito.tasa_mora, (hasta - desde).days)


def mora_pendiente(credito, hasta=None):
    """Mora ya causada y todavía sin liquidar de todo el crédito (informativo)."""
    if not credito.numero_cuotas or credito.estado != type(credito).Estado.ACTIVO:
        return CERO
    return sum((mora_causada(c, credito, hasta) for c in credito.cuotas.all()), CERO)


def liquidar_mora(credito, usuario=None, hasta=None):
    """Carga a cada cuota vencida la mora causada y la suma al saldo del
    crédito (y al cupo del cliente). Debe llamarse con el crédito bloqueado
    dentro de una transacción (la usan `registrar_abono` y el comando
    `liquidar_mora_creditos`). Devuelve el total liquidado."""
    Estado = type(credito).Estado
    hasta = hasta or timezone.localdate()
    if not credito.numero_cuotas or (credito.tasa_mora or CERO) <= 0 or credito.estado != Estado.ACTIVO:
        return CERO
    with transaction.atomic():
        cuotas = list(credito.cuotas.select_for_update().order_by('numero'))
        total = CERO
        modificadas = []
        for c in cuotas:
            m = mora_causada(c, credito, hasta)
            if m > 0:
                c.mora_cobrada = (c.mora_cobrada or CERO) + m
                c.mora_liquidada_hasta = hasta
                total += m
                modificadas.append(c)
        if total <= 0:
            return CERO
        type(cuotas[0]).objects.bulk_update(modificadas, ['mora_cobrada', 'mora_liquidada_hasta'])
        credito.saldo_pendiente += total
        credito.interes_total = (credito.interes_total or CERO) + total
        credito.save(update_fields=['saldo_pendiente', 'interes_total'])
        if credito.tipo == type(credito).Tipo.CREDITO:
            _ajustar_saldo_cliente(credito.cliente, credito.empresa, total)
        _registrar_movimiento(
            credito, 'mora', total, usuario,
            f'Mora liquidada al {hasta:%d/%m/%Y} sobre {len(modificadas)} cuota(s) vencida(s).',
            credito.saldo_pendiente,
        )
        sincronizar_cuotas(credito)
    return total


def liquidar_mora_empresa(empresa, hasta=None):
    """Liquida la mora de todos los créditos activos de la empresa que tengan
    cuotas y tasa de mora. Cada crédito en su propia transacción (uno que
    falle no frena a los demás). Devuelve (créditos con mora, total)."""
    from .models import Credito
    afectados, total = 0, CERO
    ids = Credito.objects.filter(
        empresa=empresa, estado=Credito.Estado.ACTIVO, numero_cuotas__gt=0, tasa_mora__gt=0,
    ).values_list('pk', flat=True)
    for pk in ids:
        try:
            with transaction.atomic():
                credito = Credito.objects.select_for_update().select_related('cliente').get(pk=pk)
                liquidado = liquidar_mora(credito, None, hasta)
        except Exception:  # noqa: BLE001
            logger.exception('No se pudo liquidar la mora del crédito %s', pk)
            continue
        if liquidado > 0:
            afectados += 1
            total += liquidado
    return afectados, total


def proxima_cuota(credito):
    """Primera cuota con saldo (o None)."""
    return next((c for c in credito.cuotas.all() if c.saldo > 0), None)


def resumen_plan(credito):
    """Cifras del plan para el detalle y los estados de cuenta."""
    cuotas = list(credito.cuotas.all())
    hoy = timezone.localdate()
    pendientes = [c for c in cuotas if c.saldo > 0]
    vencidas = [c for c in pendientes if c.fecha_vencimiento < hoy]
    mora = mora_pendiente(credito)
    saldo_plan = sum((c.saldo for c in pendientes), CERO)
    return {
        'cuotas': cuotas,
        'proxima': pendientes[0] if pendientes else None,
        'pagadas': len(cuotas) - len(pendientes),
        'vencidas': vencidas,
        'saldo_vencido': sum((c.saldo for c in vencidas), CERO),
        'mora_pendiente': mora,
        'saldo_total_hoy': credito.saldo_pendiente + mora,
        # Cargos que no están en las cuotas (p. ej. notas débito).
        'otros_cargos': max(CERO, credito.saldo_pendiente - saldo_plan),
    }


# ------------------------------------------------------------- historial

def historial_credito(credito):
    """Línea de tiempo del crédito: registro, abono inicial, plan, mora,
    abonos y reversos, notas crédito/débito y anulación. Una lista de dicts
    `fecha, tipo, concepto, detalle, cargo, abono, saldo, usuario` ordenada
    por fecha. `saldo` solo se informa cuando es un dato guardado."""
    from sales.models import NotaVenta

    venta = credito.venta
    eventos = [{
        'fecha': credito.fecha_creacion, 'tipo': 'creacion',
        'concepto': f'{NOMBRES.get(credito.tipo, "Crédito")} · venta {venta.numero}',
        'detalle': 'Registro del crédito', 'cargo': credito.valor_total + _notas_debito_ajuste(credito, venta),
        'abono': CERO, 'saldo': None, 'usuario': credito.creado_por.username if credito.creado_por else '',
    }]
    for p in venta.pagos.select_related('metodo_pago'):
        if p.metodo_pago.codigo in FORMAS_FINANCIADAS:
            continue
        eventos.append({
            'fecha': credito.fecha_creacion, 'tipo': 'abono_inicial', 'concepto': 'Abono inicial',
            'detalle': p.metodo_pago.nombre, 'cargo': CERO, 'abono': p.valor, 'saldo': None, 'usuario': '',
        })
    for m in credito.movimientos.select_related('usuario'):
        if m.tipo == 'creacion':
            continue                                   # ya representado arriba
        eventos.append({
            'fecha': m.fecha, 'tipo': m.tipo, 'concepto': m.get_tipo_display(), 'detalle': m.detalle,
            'cargo': m.valor if m.tipo in ('plan', 'mora') else CERO, 'abono': CERO,
            'saldo': m.saldo_posterior, 'usuario': m.usuario.username if m.usuario else '',
        })
    for a in credito.abonos.select_related('metodo_pago', 'registrado_por'):
        reverso = a.valor < 0
        eventos.append({
            'fecha': a.fecha, 'tipo': 'reverso' if reverso else 'pago',
            'concepto': 'Reverso de pago' if reverso else a.get_tipo_display(),
            'detalle': f'{a.metodo_pago.nombre}' + (f' · {a.observaciones}' if a.observaciones else ''),
            'cargo': -a.valor if reverso else CERO, 'abono': a.valor if not reverso else CERO,
            'saldo': a.saldo_posterior, 'usuario': a.registrado_por.username if a.registrado_por else '',
        })
    for n in NotaVenta.objects.filter(venta=venta).select_related('usuario'):
        credito_nota = n.tipo == NotaVenta.Tipo.CREDITO
        valor = n.valor_a_cartera or CERO
        eventos.append({
            'fecha': n.fecha, 'tipo': 'nota', 'concepto': f'{n.numero} · {n.get_motivo_display()}',
            'detalle': (n.detalle or '')[:120], 'cargo': CERO if credito_nota else valor,
            'abono': valor if credito_nota else CERO, 'saldo': None,
            'usuario': n.usuario.username if n.usuario else '',
        })
    eventos.sort(key=lambda e: e['fecha'])
    return eventos


def _notas_debito_ajuste(credito, venta):
    """El cargo inicial se muestra con el valor original de la venta: se
    revierte lo que las notas hayan movido de `valor_total` (cada nota ya
    aparece como su propia fila)."""
    from sales.models import NotaVenta
    delta = CERO
    for n in NotaVenta.objects.filter(venta=venta):
        a_cartera = n.valor_a_cartera or CERO
        if n.tipo == NotaVenta.Tipo.DEBITO:
            delta -= a_cartera
        else:
            delta += n.valor                       # la nota crédito redujo valor_total en `valor`
    return delta


# --------------------------------------------------------------- cartera

BUCKETS = (
    ('corriente', 'Corriente (sin vencer)'),
    ('d1_30', '1 a 30 días'),
    ('d31_60', '31 a 60 días'),
    ('d61_90', '61 a 90 días'),
    ('d90_mas', 'Más de 90 días'),
)


def _bucket(dias):
    if dias <= 0:
        return 'corriente'
    if dias <= 30:
        return 'd1_30'
    if dias <= 60:
        return 'd31_60'
    if dias <= 90:
        return 'd61_90'
    return 'd90_mas'


def cartera(empresa, hoy=None):
    """Cartera por cobrar de la empresa por edades de mora.

    Por cada crédito activo con saldo: si tiene plan, cada cuota pendiente
    se ubica según sus días de atraso; si no tiene plan, todo el saldo se
    ubica según su fecha de vencimiento (sin fecha = corriente). Devuelve
    `{'filas': [...por crédito...], 'totales': {bucket: valor}, 'total': Decimal,
    'por_cliente': [...]}`."""
    from .models import Credito
    hoy = hoy or timezone.localdate()
    qs = (Credito.objects.filter(empresa=empresa, estado=Credito.Estado.ACTIVO, saldo_pendiente__gt=0)
          .select_related('cliente', 'venta').prefetch_related('cuotas').order_by('cliente__nombre', 'pk'))
    totales = {k: CERO for k, _ in BUCKETS}
    filas = []
    por_cliente = {}
    for c in qs:
        edades = {k: CERO for k, _ in BUCKETS}
        mora = CERO
        if c.numero_cuotas:
            plan_pendiente = CERO
            for q in c.cuotas.all():
                if q.saldo > 0:
                    edades[_bucket((hoy - q.fecha_vencimiento).days)] += q.saldo
                    plan_pendiente += q.saldo
                    mora += mora_causada(q, c, hoy)
            extra = c.saldo_pendiente - plan_pendiente
            if extra > 0:                           # cargos fuera del plan (notas débito)
                edades['corriente'] += extra
        else:
            dias = (hoy - c.fecha_vencimiento).days if c.fecha_vencimiento else 0
            edades[_bucket(dias)] += c.saldo_pendiente
        for k in edades:
            totales[k] += edades[k]
        vencido = sum((v for k, v in edades.items() if k != 'corriente'), CERO)
        filas.append({
            'credito': c, 'edades': edades, 'saldo': c.saldo_pendiente, 'vencido': vencido, 'mora': mora,
            'cuotas_vencidas': sum(1 for q in c.cuotas.all() if q.saldo > 0 and q.fecha_vencimiento < hoy),
        })
        acum = por_cliente.setdefault(c.cliente_id, {
            'cliente': c.cliente, 'creditos': 0, 'saldo': CERO, 'vencido': CERO, 'mora': CERO,
        })
        acum['creditos'] += 1
        acum['saldo'] += c.saldo_pendiente
        acum['vencido'] += vencido
        acum['mora'] += mora
    return {
        'filas': filas, 'totales': totales, 'total': sum(totales.values(), CERO),
        'por_cliente': sorted(por_cliente.values(), key=lambda x: -x['saldo']),
        'mora_total': sum((f['mora'] for f in filas), CERO),
    }


def estado_de_cuenta_cliente(empresa, cliente):
    """Créditos activos y movimientos recientes de un cliente en la empresa."""
    from .models import Credito
    creditos = list(Credito.objects.filter(empresa=empresa, cliente=cliente)
                    .select_related('venta').prefetch_related('cuotas', 'abonos').order_by('-fecha_creacion'))
    activos = [c for c in creditos if c.estado == Credito.Estado.ACTIVO]
    return {
        'creditos': creditos,
        'saldo_total': sum((c.saldo_pendiente for c in activos), CERO),
        'mora_total': sum((mora_pendiente(c) for c in activos), CERO),
    }

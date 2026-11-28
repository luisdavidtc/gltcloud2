"""Lógica de negocio de Ingresos (cobros a clientes) y Egresos (gastos).

Integración (todo explícito, sin señales, igual que Créditos y Compras):

- Caja:       efectivo (`metodo.codigo == 'efectivo'` o `afecta_caja`) -> un
              `CashMovement` manual en la caja ABIERTA de quien registra
              (ingreso = INGRESO, gasto = GASTO). Entra al cierre de caja y,
              por el neto del día, a CAJA MAYOR (`company.tesoreria`), como
              cualquier otro movimiento manual: aquí NO se acredita aparte.
- Tesorería:  cualquier otro método -> `tesoreria.registrar` (libro del método;
              un egreso nunca lo deja en negativo).
- Créditos:   un ingreso puede aplicarse a cuentas por cobrar. La aplicación NO
              mueve dinero otra vez (el dinero ya entró una sola vez en caja o
              tesorería): crea un `AbonoCredito` sin movimiento de caja y ajusta
              saldo, estado y cupo del cliente igual que `creditos.services`.
- Clientes:   el dinero que no se aplica queda como SALDO A FAVOR
              (`SaldoFavorCliente` + libro `MovimientoSaldoFavor`).
- Inventario: no interviene (cobros y gastos no mueven existencias).

Anulaciones: nada se borra. Se genera el contraasiento (ajuste en caja con
signo contrario o movimiento inverso en el libro del método), se revierten
aplicaciones y saldo a favor, y el documento queda `anulado` con quién, cuándo
y por qué.
"""

from decimal import Decimal, InvalidOperation

from django.db import IntegrityError, transaction
from django.db.models import Q, Sum
from django.utils import timezone

from cashregister import services as caja
from cashregister.daily import fecha_operacion
from cashregister.models import CashMovement
from company import tesoreria
from company.models import Company, MovimientoMetodoPago, PaymentMethod
from core.modulos import empresa_tiene_modulo
from creditos import services as creditos_services
from creditos.models import AbonoCredito, Credito

from .models import (
    AplicacionIngreso, CategoriaGasto, Estado, Gasto, IngresoCliente,
    MovimientoSaldoFavor, SaldoFavorCliente,
)

CERO = Decimal('0')
VALOR_MAXIMO = Decimal('9999999999.99')
CODIGO_SALDO_FAVOR = 'saldo-favor'
CATEGORIAS_BASE = [
    'Arriendo', 'Servicios públicos', 'Nómina y honorarios', 'Transporte y domicilios',
    'Papelería y aseo', 'Mantenimiento', 'Publicidad', 'Impuestos y tasas',
    'Comisiones bancarias', 'Otros gastos',
]


# ------------------------------------------------------------------ utilidades

def _valor(valor):
    try:
        valor = Decimal(str(valor).strip().replace(',', '.')).quantize(Decimal('0.01'))
    except (InvalidOperation, AttributeError):
        raise ValueError('El valor no es válido.')
    if valor <= 0:
        raise ValueError('El valor debe ser mayor a cero.')
    if valor > VALOR_MAXIMO:
        raise ValueError('El valor es demasiado grande.')
    return valor


def _texto(valor, nombre, minimo=3, maximo=150, *, mayusculas=False):
    valor = ' '.join((valor or '').split())
    if len(valor) < minimo:
        raise ValueError(f'Indica {nombre} (mínimo {minimo} caracteres).')
    return (valor.upper() if mayusculas else valor)[:maximo]


def _fecha(fecha, empresa):
    if fecha is None:
        raise ValueError('Indica la fecha.')
    if fecha > fecha_operacion(empresa):
        raise ValueError('La fecha no puede ser futura.')
    return fecha


def es_efectivo(metodo):
    return metodo.codigo == 'efectivo' or metodo.afecta_caja


def metodos_disponibles(empresa, *, incluir_caja_mayor=False):
    """Métodos con los que se puede recibir o pagar dinero (sin los internos de
    crédito/plan separe ni el de saldo a favor)."""
    if incluir_caja_mayor:
        company = Company.para_empresa(empresa)
        tesoreria.asegurar_metodos_tesoreria(company)
        activos = company.metodos_pago.filter(activo=True).order_by('orden', 'nombre')
    else:
        activos = PaymentMethod.activos_de(empresa)
    return (activos
            .exclude(codigo__in=creditos_services.FORMAS_FINANCIADAS)
            .exclude(codigo=CODIGO_SALDO_FAVOR))


def metodos_para_gasto(empresa, usuario):
    return metodos_disponibles(empresa, incluir_caja_mayor=usuario.rol_en(empresa) == usuario.Roles.ADMIN)


def _metodo(empresa, metodo_id, *, disponibles=None):
    metodo = None
    if str(metodo_id or '').isdigit():
        if disponibles is None:
            disponibles = metodos_disponibles(empresa)
        metodo = disponibles.filter(pk=metodo_id).first()
    if metodo is None:
        raise ValueError('Selecciona un método de pago válido.')
    return metodo


def metodo_saldo_favor(empresa):
    """Método interno (inactivo: no sale en el POS) con el que se registran en
    Créditos los abonos pagados con saldo a favor. Se reutiliza, nunca se duplica."""
    company = Company.para_empresa(empresa)
    metodo = PaymentMethod.objects.filter(company=company, codigo=CODIGO_SALDO_FAVOR).first()
    if metodo is None:
        metodo = PaymentMethod.objects.create(
            company=company, nombre='Saldo a favor', codigo=CODIGO_SALDO_FAVOR, icono='💳',
            afecta_caja=False, activo=False, orden=901,
        )
    return metodo


def _cliente(empresa, cliente_id):
    from clients.models import Client

    cliente = None
    if str(cliente_id or '').isdigit():
        cliente = Client.objects.filter(
            pk=cliente_id, disponibilidad__empresa=empresa, disponibilidad__activo=True,
        ).first()
    if cliente is None:
        raise ValueError('Selecciona un cliente válido.')
    if cliente.documento == creditos_services.CODIGO_CLIENTE_MOSTRADOR:
        raise ValueError('Selecciona un cliente real, no Cliente Mostrador.')
    return cliente


def _consecutivo(doc, prefijo):
    doc.numero = f'{prefijo}-{doc.pk:06d}'
    doc.save(update_fields=['numero'])


# ---------------------------------------------------- movimiento de dinero (1 sola vez)

def mover_dinero(empresa, usuario, metodo, valor, *, entrada, fecha, concepto, descripcion):
    """Registra el dinero UNA vez: caja (efectivo) o libro del método. Devuelve
    (sesion, movimiento_caja, movimiento_metodo)."""
    sesion = caja.caja_abierta_de(usuario, empresa)
    if sesion:
        sesion.validar_metodo(metodo)
    if es_efectivo(metodo):
        if sesion is None:
            raise ValueError('Debes abrir tu caja para registrar movimientos en efectivo.')
        if fecha != sesion.business_date:
            raise ValueError('Los movimientos en efectivo se registran con la fecha de la caja abierta (hoy).')
        if not entrada:
            saldo_caja = caja.calcular_resumen_movimientos(sesion)[0]['saldo_actual']
            if valor > saldo_caja:
                faltante = valor - saldo_caja
                raise ValueError(
                    f'Efectivo insuficiente en la caja abierta para este egreso: '
                    f'disponible {tesoreria.dinero(saldo_caja)}, se necesitan {tesoreria.dinero(valor)} '
                    f'(faltan {tesoreria.dinero(faltante)}). '
                    f'Opciones: (1) registrar un ingreso de efectivo en caja, '
                    f'(2) usar otro método de pago (Bancolombia, Caja mayor, etc.), '
                    f'(3) hacer un traslado en Contabilidad → Bancos y pagar con esa cuenta.'
                )
        movimiento = CashMovement.objects.create(
            sesion=sesion, usuario=usuario, concepto=concepto[:150], descripcion=descripcion, valor=valor,
            tipo=CashMovement.Tipo.INGRESO if entrada else CashMovement.Tipo.GASTO,
        )
        return sesion, movimiento, None
    tipo = MovimientoMetodoPago.Tipo.INGRESO if entrada else MovimientoMetodoPago.Tipo.EGRESO
    try:
        movimiento = tesoreria.registrar(
            metodo, tipo, valor, concepto, fecha=fecha, usuario=usuario,
            sesion_id=sesion.pk if sesion and sesion.caja_id else None,
        )
    except ValueError as e:
        msg = str(e)
        if not entrada and 'Saldo insuficiente' in msg:
            msg = msg.replace('para el egreso', 'para este gasto/egreso')
        raise ValueError(msg) from e
    return sesion if sesion and sesion.caja_id else None, None, movimiento


def _revertir_dinero(empresa, usuario, doc, *, era_entrada, concepto):
    """Contraasiento del dinero de `doc`: ajuste en la caja abierta de quien anula
    (efectivo) o movimiento inverso en el libro del método. Devuelve (caja, metodo)."""
    valor = doc.valor
    sesion = caja.caja_abierta_de(usuario, empresa)
    if sesion and doc.metodo_pago_id:
        sesion.validar_metodo(doc.metodo_pago)
    if doc.movimiento_caja_id:
        if sesion is None:
            raise ValueError('Debes abrir tu caja para anular un movimiento en efectivo.')
        tipo = CashMovement.Tipo.AJUSTE_NEGATIVO if era_entrada else CashMovement.Tipo.AJUSTE_POSITIVO
        return CashMovement.objects.create(
            sesion=sesion, usuario=usuario, tipo=tipo, concepto=concepto[:150],
            descripcion=f'Contraasiento del documento {doc.numero}.', valor=valor,
        ), None
    if doc.movimiento_metodo_id:
        tipo = MovimientoMetodoPago.Tipo.EGRESO if era_entrada else MovimientoMetodoPago.Tipo.INGRESO
        return None, tesoreria.registrar(
            doc.metodo_pago, tipo, valor, concepto, fecha=fecha_operacion(empresa), usuario=usuario,
            sesion_id=sesion.pk if sesion and sesion.caja_id else None,
        )
    return None, None


# --------------------------------------------------------------------- créditos

def creditos_pendientes(empresa, cliente):
    """Deudas abiertas del cliente, las más antiguas / próximas a vencer primero."""
    if not empresa_tiene_modulo(empresa, 'creditos'):
        return []
    qs = Credito.objects.filter(
        empresa=empresa, cliente=cliente, estado=Credito.Estado.ACTIVO, saldo_pendiente__gt=0,
    ).select_related('venta').order_by('fecha_creacion')
    return sorted(qs, key=lambda c: (c.fecha_vencimiento is None, c.fecha_vencimiento, c.fecha_creacion))


def deuda_pendiente(empresa, cliente):
    return sum((c.saldo_pendiente for c in creditos_pendientes(empresa, cliente)), CERO)


def saldo_favor(empresa, cliente):
    obj = SaldoFavorCliente.objects.filter(empresa=empresa, cliente=cliente).first()
    return obj.saldo if obj else CERO


def _abonar(credito_id, empresa, metodo, valor, usuario, sesion, referencia, observaciones):
    credito = Credito.objects.select_for_update().select_related('cliente', 'venta').get(pk=credito_id, empresa=empresa)
    if credito.estado != Credito.Estado.ACTIVO:
        raise ValueError(f'El crédito de la venta {credito.venta.numero} ya no admite pagos.')
    if valor > credito.saldo_pendiente:
        raise ValueError(f'El valor supera el saldo pendiente del crédito {credito.venta.numero}.')
    nuevo = credito.saldo_pendiente - valor
    abono = AbonoCredito.objects.create(
        credito=credito, metodo_pago=metodo, valor=valor, observaciones=observaciones[:255],
        registrado_por=usuario, sesion_caja=sesion, movimiento_caja=None,
        saldo_posterior=nuevo, referencia=referencia[:40],
    )
    credito.saldo_pendiente = nuevo
    if nuevo <= 0:
        credito.saldo_pendiente = CERO
        credito.estado = Credito.Estado.PAGADO
    credito.save(update_fields=['saldo_pendiente', 'estado'])
    if credito.tipo == Credito.Tipo.CREDITO:
        creditos_services._ajustar_saldo_cliente(credito.cliente, empresa, -valor)
    creditos_services.sincronizar_cuotas(credito)      # no-op si el crédito no tiene plan de cuotas
    return abono


def _desabonar(abono, empresa, usuario, referencia, observaciones):
    """Contraasiento de un abono: abono negativo + saldo/estado/cupo restaurados."""
    credito = Credito.objects.select_for_update().select_related('cliente', 'venta').get(
        pk=abono.credito_id, empresa=empresa)
    if credito.estado == Credito.Estado.ANULADO:
        raise ValueError(f'El crédito de la venta {credito.venta.numero} está anulado; no se puede revertir el pago.')
    nuevo = credito.saldo_pendiente + abono.valor
    if nuevo > credito.valor_total + (credito.interes_total or CERO):
        raise ValueError(f'El reverso dejaría el crédito {credito.venta.numero} con más saldo que su valor total.')
    reverso = AbonoCredito.objects.create(
        credito=credito, metodo_pago=abono.metodo_pago, valor=-abono.valor, observaciones=observaciones[:255],
        registrado_por=usuario, sesion_caja=None, movimiento_caja=None,
        saldo_posterior=nuevo, referencia=referencia[:40],
    )
    credito.saldo_pendiente = nuevo
    if credito.estado == Credito.Estado.PAGADO and nuevo > 0:
        credito.estado = Credito.Estado.ACTIVO
    credito.save(update_fields=['saldo_pendiente', 'estado'])
    if credito.tipo == Credito.Tipo.CREDITO:
        creditos_services._ajustar_saldo_cliente(credito.cliente, empresa, abono.valor)
    creditos_services.sincronizar_cuotas(credito)
    return reverso


# ------------------------------------------------------------- saldo a favor (libro)

def _mover_saldo(empresa, cliente, tipo, valor, usuario, **extra):
    obj, _ = SaldoFavorCliente.objects.get_or_create(empresa=empresa, cliente=cliente)
    obj = SaldoFavorCliente.objects.select_for_update().get(pk=obj.pk)
    delta = valor if tipo in MovimientoSaldoFavor.SUMAN else -valor
    nuevo = obj.saldo + delta
    if nuevo < 0:
        raise ValueError(f'Saldo a favor insuficiente: disponible {tesoreria.dinero(obj.saldo)}.')
    obj.saldo = nuevo
    obj.save(update_fields=['saldo'])
    return MovimientoSaldoFavor.objects.create(
        empresa=empresa, cliente=cliente, tipo=tipo, valor=valor, saldo_posterior=nuevo, usuario=usuario, **extra,
    )


# ====================================================================== INGRESOS

def registrar_ingreso(empresa, usuario, *, cliente_id, metodo_id, valor, fecha, concepto,
                      observaciones='', destino='saldo', credito_id=None, excedente_a_saldo=False,
                      referencia='', corrige_id=None):
    """Registra el dinero recibido de un cliente. Devuelve (ingreso, creado).

    `destino`: 'deuda' (aplica a sus cuentas por cobrar; si `credito_id` se
    indica, solo a esa) o 'saldo' (todo queda como saldo a favor). Si en
    'deuda' el valor supera lo adeudado, el excedente solo se acepta con
    `excedente_a_saldo=True` y queda como saldo a favor.

    Idempotente: la misma `referencia` nunca crea dos ingresos."""
    referencia = (referencia or '').strip()[:40]
    try:
        return _registrar_ingreso(
            empresa, usuario, cliente_id, metodo_id, valor, fecha, concepto, observaciones,
            destino, credito_id, excedente_a_saldo, referencia, corrige_id,
        )
    except IntegrityError:
        previo = IngresoCliente.objects.filter(empresa=empresa, referencia=referencia).first() if referencia else None
        if previo is not None:
            return previo, False
        raise


def _registrar_ingreso(empresa, usuario, cliente_id, metodo_id, valor, fecha, concepto, observaciones,
                       destino, credito_id, excedente_a_saldo, referencia, corrige_id):
    with transaction.atomic():
        if referencia:
            previo = IngresoCliente.objects.filter(empresa=empresa, referencia=referencia).first()
            if previo is not None:
                return previo, False
        cliente = _cliente(empresa, cliente_id)
        metodo = _metodo(empresa, metodo_id)
        valor = _valor(valor)
        fecha = _fecha(fecha, empresa)
        concepto = _texto(concepto, 'el concepto', mayusculas=True)
        if destino not in ('deuda', 'saldo'):
            raise ValueError('Elige si el dinero se aplica a una deuda o queda como saldo a favor.')

        corrige = None
        if corrige_id:
            corrige = IngresoCliente.objects.filter(
                pk=corrige_id, empresa=empresa, estado=Estado.ANULADO, correcciones__isnull=True).first()
            if corrige is None:
                raise ValueError('El ingreso que se quiere corregir no existe, no está anulado o ya fue corregido.')

        creditos = []
        a_deuda = CERO
        if destino == 'deuda':
            if not empresa_tiene_modulo(empresa, 'creditos'):
                raise ValueError('El módulo Créditos no está activo para tu empresa.')
            creditos = creditos_pendientes(empresa, cliente)
            if credito_id:
                creditos = [c for c in creditos if str(c.pk) == str(credito_id)]
            if not creditos:
                raise ValueError('El cliente no tiene deudas pendientes para aplicar este pago.')
            deuda = sum((c.saldo_pendiente for c in creditos), CERO)
            a_deuda = min(valor, deuda)
            if valor > deuda and not excedente_a_saldo:
                raise ValueError(
                    f'El valor supera la deuda pendiente ({tesoreria.dinero(deuda)}). Reduce el valor o '
                    'marca que el excedente quede como saldo a favor.')
        a_saldo = valor - a_deuda

        ingreso = IngresoCliente.objects.create(
            empresa=empresa, cliente=cliente, metodo_pago=metodo, valor=valor, fecha=fecha,
            concepto=concepto, observaciones=(observaciones or '').strip().upper(), referencia=referencia,
            registrado_por=usuario, valor_aplicado=a_deuda, valor_saldo_favor=a_saldo, corrige=corrige,
        )
        _consecutivo(ingreso, 'ING')

        sesion, mov_caja, mov_metodo = mover_dinero(
            empresa, usuario, metodo, valor, entrada=True, fecha=fecha,
            concepto=f'Ingreso {ingreso.numero} - {cliente.nombre_completo}',
            descripcion=f'{concepto}. Cliente: {cliente.nombre_completo} ({cliente.documento}).',
        )
        ingreso.sesion_caja, ingreso.movimiento_caja, ingreso.movimiento_metodo = sesion, mov_caja, mov_metodo
        ingreso.save(update_fields=['sesion_caja', 'movimiento_caja', 'movimiento_metodo'])

        restante = a_deuda
        for credito in creditos:
            if restante <= 0:
                break
            parte = min(restante, credito.saldo_pendiente)
            abono = _abonar(
                credito.pk, empresa, metodo, parte, usuario, sesion, f'ING{ingreso.pk}',
                f'Aplicación del ingreso {ingreso.numero}',
            )
            AplicacionIngreso.objects.create(ingreso=ingreso, credito=credito, valor=parte, abono=abono)
            restante -= parte

        if a_saldo > 0:
            _mover_saldo(
                empresa, cliente, MovimientoSaldoFavor.Tipo.DEPOSITO, a_saldo, usuario,
                ingreso=ingreso, descripcion=f'Ingreso {ingreso.numero}: {concepto}'[:255],
            )
        return ingreso, True


def anular_ingreso(empresa, usuario, ingreso_id, motivo):
    """Anula un ingreso confirmado con contraasientos auditables."""
    motivo = _texto(motivo, 'el motivo de la anulación', minimo=5, maximo=255)
    with transaction.atomic():
        ingreso = (IngresoCliente.objects.select_for_update()
                   .select_related('cliente', 'metodo_pago').get(pk=ingreso_id, empresa=empresa))
        if ingreso.estado != Estado.CONFIRMADO:
            raise ValueError('Este ingreso ya está anulado.')

        if ingreso.valor_saldo_favor > 0:
            try:
                _mover_saldo(
                    empresa, ingreso.cliente, MovimientoSaldoFavor.Tipo.REVERSO_DEPOSITO, ingreso.valor_saldo_favor,
                    usuario, ingreso=ingreso, descripcion=f'Anulación del ingreso {ingreso.numero}'[:255],
                )
            except ValueError:
                raise ValueError(
                    'No se puede anular: el cliente ya utilizó parte del saldo a favor de este ingreso. '
                    'Revierte primero esa aplicación en su estado de cuenta.')
        for aplicacion in ingreso.aplicaciones.select_related('abono', 'abono__credito').filter(abono_reverso__isnull=True):
            reverso = _desabonar(
                aplicacion.abono, empresa, usuario, f'ANU{ingreso.pk}',
                f'Reverso por anulación del ingreso {ingreso.numero}',
            )
            aplicacion.abono_reverso = reverso
            aplicacion.save(update_fields=['abono_reverso'])

        rev_caja, rev_metodo = _revertir_dinero(
            empresa, usuario, ingreso, era_entrada=True, concepto=f'Anulación ingreso {ingreso.numero}')
        ingreso.reverso_caja, ingreso.reverso_metodo = rev_caja, rev_metodo
        ingreso.estado = Estado.ANULADO
        ingreso.anulado_por, ingreso.fecha_anulacion, ingreso.motivo_anulacion = usuario, timezone.now(), motivo
        ingreso.save()
        return ingreso


# --------------------------------------------------------- uso del saldo a favor

def usar_saldo_favor(empresa, usuario, *, cliente_id, credito_id, valor, referencia=''):
    """Aplica saldo a favor del cliente al pago de una de sus deudas (sin mover
    caja ni tesorería: el dinero ya entró cuando se recibió). Idempotente por
    `referencia`. Para pagar compras o servicios nuevos, esta misma función
    (`usar_saldo_favor`) es el punto de integración reutilizable."""
    referencia = (referencia or '').strip()[:40]
    with transaction.atomic():
        cliente = _cliente(empresa, cliente_id)
        valor = _valor(valor)
        if not empresa_tiene_modulo(empresa, 'creditos'):
            raise ValueError('El módulo Créditos no está activo para tu empresa.')
        if referencia:
            previo = MovimientoSaldoFavor.objects.filter(
                empresa=empresa, cliente=cliente, abono__referencia=f'SF{referencia}'[:40]).first()
            if previo is not None:
                return previo
        credito = Credito.objects.filter(pk=credito_id, empresa=empresa, cliente=cliente).first()
        if credito is None:
            raise ValueError('Selecciona una deuda válida del cliente.')
        abono = _abonar(
            credito.pk, empresa, metodo_saldo_favor(empresa), valor, usuario, None,
            f'SF{referencia}' if referencia else '', 'Pago con saldo a favor del cliente',
        )
        return _mover_saldo(
            empresa, cliente, MovimientoSaldoFavor.Tipo.USO, valor, usuario, credito=credito, abono=abono,
            descripcion=f'Aplicado a la deuda de la venta {credito.venta.numero}'[:255],
        )


def revertir_uso_saldo_favor(empresa, usuario, movimiento_id, motivo):
    motivo = _texto(motivo, 'el motivo del reverso', minimo=5, maximo=200)
    with transaction.atomic():
        mov = MovimientoSaldoFavor.objects.select_for_update().select_related('cliente', 'abono').get(
            pk=movimiento_id, empresa=empresa, tipo=MovimientoSaldoFavor.Tipo.USO)
        if hasattr(mov, 'reverso'):
            raise ValueError('Esta aplicación ya fue revertida.')
        _desabonar(mov.abono, empresa, usuario, f'RSF{mov.pk}', f'Reverso de pago con saldo a favor: {motivo}')
        return _mover_saldo(
            empresa, mov.cliente, MovimientoSaldoFavor.Tipo.REVERSO_USO, mov.valor, usuario,
            credito=mov.credito, revierte=mov, descripcion=f'Reverso: {motivo}'[:255],
        )


# ======================================================================= GASTOS

def categorias_de(empresa):
    """Categorías activas; la primera vez se siembran las básicas (idempotente)."""
    if not CategoriaGasto.objects.filter(empresa=empresa).exists():
        for nombre in CATEGORIAS_BASE:
            CategoriaGasto.objects.get_or_create(empresa=empresa, nombre=nombre)
    return CategoriaGasto.objects.filter(empresa=empresa, activo=True)


def crear_categoria(empresa, nombre):
    """Crea una categoría propia de la empresa. Devuelve (categoria, creada).
    No duplica: sin distinguir mayúsculas/minúsculas ni espacios de más; si
    existía desactivada, se reactiva. Nunca ve ni toca categorías de otra
    empresa."""
    nombre = ' '.join((nombre or '').split())
    if len(nombre) < 2:
        raise ValueError('El nombre de la categoría debe tener al menos 2 caracteres.')
    if len(nombre) > 80:
        raise ValueError('El nombre de la categoría no puede superar 80 caracteres.')
    with transaction.atomic():
        existente = CategoriaGasto.objects.filter(empresa=empresa, nombre__iexact=nombre).first()
        if existente is None:
            try:
                with transaction.atomic():
                    return CategoriaGasto.objects.create(empresa=empresa, nombre=nombre), True
            except IntegrityError:  # otra petición la creó al mismo tiempo
                existente = CategoriaGasto.objects.get(empresa=empresa, nombre__iexact=nombre)
        if not existente.activo:
            existente.activo = True
            existente.save(update_fields=['activo'])
            return existente, True
        return existente, False


def _categoria(empresa, categoria_id, nueva):
    if ' '.join((nueva or '').split()):
        return crear_categoria(empresa, nueva)[0]
    categoria = None
    if str(categoria_id or '').isdigit():
        categoria = categorias_de(empresa).filter(pk=categoria_id).first()
    if categoria is None:
        raise ValueError('Selecciona una categoría.')
    return categoria


def proveedores_de(empresa):
    from providers.models import Proveedor

    return Proveedor.objects.filter(
        Q(empresa=empresa) | Q(disponibilidad__empresa=empresa, disponibilidad__activo=True),
        estado='activo',
    ).distinct()


def buscar_proveedores(empresa, q, limite=15):
    """Búsqueda dinámica de proveedores activos de la empresa por nombre,
    razón social, NIT o documento (mínimo 2 caracteres). Nunca devuelve la lista completa."""
    q = ' '.join((q or '').split())
    if len(q) < 2:
        return []
    solo_digitos = ''.join(ch for ch in q if ch.isdigit())
    filtro = (Q(razon_social__icontains=q) | Q(nombre_comercial__icontains=q)
              | Q(nit__icontains=q) | Q(documento__icontains=q))
    if len(solo_digitos) >= 2 and solo_digitos != q:
        filtro |= Q(nit__icontains=solo_digitos) | Q(documento__icontains=solo_digitos)
    return list(proveedores_de(empresa).filter(filtro).order_by('razon_social')[:limite])


def _proveedor(empresa, proveedor_id):
    if not str(proveedor_id or '').strip():
        return None
    from providers.models import Proveedor

    proveedor = None
    if str(proveedor_id).isdigit():
        proveedor = Proveedor.objects.filter(
            Q(empresa=empresa) | Q(disponibilidad__empresa=empresa, disponibilidad__activo=True), pk=proveedor_id,
        ).distinct().first()
    if proveedor is None:
        raise ValueError('El proveedor seleccionado no es válido.')
    return proveedor


def registrar_gasto(empresa, usuario, *, categoria_id=None, nueva_categoria='', descripcion, valor, fecha,
                    metodo_id, proveedor_id=None, numero_comprobante='', comprobante=None,
                    observaciones='', referencia='', corrige_id=None,
                    empleado_id=None, tipo_gasto_nomina=''):
    """Registra un gasto y descuenta el dinero una sola vez (caja o libro del
    método). Devuelve (gasto, creado). Idempotente por `referencia`.

    Si se indica empleado_id, vincula el gasto al historial del empleado
    (anticipo/adelanto) sin duplicar movimientos de caja/tesorería.
    """
    referencia = (referencia or '').strip()[:40]
    try:
        return _registrar_gasto(
            empresa, usuario, categoria_id, nueva_categoria, descripcion, valor, fecha, metodo_id,
            proveedor_id, numero_comprobante, comprobante, observaciones, referencia, corrige_id,
            empleado_id, tipo_gasto_nomina,
        )
    except IntegrityError:
        previo = Gasto.objects.filter(empresa=empresa, referencia=referencia).first() if referencia else None
        if previo is not None:
            return previo, False
        raise


def _registrar_gasto(empresa, usuario, categoria_id, nueva_categoria, descripcion, valor, fecha, metodo_id,
                     proveedor_id, numero_comprobante, comprobante, observaciones, referencia, corrige_id,
                     empleado_id=None, tipo_gasto_nomina=''):
    with transaction.atomic():
        if referencia:
            previo = Gasto.objects.filter(empresa=empresa, referencia=referencia).first()
            if previo is not None:
                return previo, False
        metodo = _metodo(empresa, metodo_id, disponibles=metodos_para_gasto(empresa, usuario))
        valor = _valor(valor)
        fecha = _fecha(fecha, empresa)
        descripcion = _texto(descripcion, 'la descripción', maximo=200, mayusculas=True)
        categoria = _categoria(empresa, categoria_id, nueva_categoria)
        proveedor = _proveedor(empresa, proveedor_id)
        corrige = None
        if corrige_id:
            corrige = Gasto.objects.filter(
                pk=corrige_id, empresa=empresa, estado=Estado.ANULADO, correcciones__isnull=True).first()
            if corrige is None:
                raise ValueError('El gasto que se quiere corregir no existe, no está anulado o ya fue corregido.')

        empleado = None
        tipo_nom = (tipo_gasto_nomina or '').strip()
        if empleado_id:
            from nomina.models import Empleado
            empleado = Empleado.objects.filter(pk=empleado_id, empresa=empresa, estado='activo').first()
            if empleado is None:
                raise ValueError('El empleado seleccionado no es válido o no está activo.')
            if not tipo_nom:
                tipo_nom = 'anticipo'

        gasto = Gasto.objects.create(
            empresa=empresa, categoria=categoria, descripcion=descripcion, valor=valor, fecha=fecha,
            metodo_pago=metodo, proveedor=proveedor, numero_comprobante=(numero_comprobante or '').strip()[:60],
            observaciones=(observaciones or '').strip().upper(), referencia=referencia, registrado_por=usuario,
            corrige=corrige, empleado=empleado, tipo_gasto_nomina=tipo_nom,
        )
        if comprobante:
            gasto.comprobante = comprobante
            gasto.save(update_fields=['comprobante'])
        _consecutivo(gasto, 'GAS')

        sesion, mov_caja, mov_metodo = mover_dinero(
            empresa, usuario, metodo, valor, entrada=False, fecha=fecha,
            concepto=f'Gasto {gasto.numero} - {categoria.nombre}',
            descripcion=f'{descripcion}' + (f' · Proveedor: {proveedor}' if proveedor else ''),
        )
        gasto.sesion_caja, gasto.movimiento_caja, gasto.movimiento_metodo = sesion, mov_caja, mov_metodo
        gasto.save(update_fields=['sesion_caja', 'movimiento_caja', 'movimiento_metodo'])

        # Vincular al historial de nómina (anticipo/adelanto) sin duplicar dinero
        if empleado and tipo_nom in ('anticipo', 'adelanto', 'otro'):
            from nomina.services import registrar_anticipo_desde_gasto
            from nomina.models import TipoAnticipo
            tipo_map = {
                'anticipo': TipoAnticipo.ANTICIPO,
                'adelanto': TipoAnticipo.ADELANTO,
                'otro': TipoAnticipo.OTRO,
            }
            registrar_anticipo_desde_gasto(
                empresa, usuario, gasto, empleado,
                tipo=tipo_map.get(tipo_nom, TipoAnticipo.ANTICIPO),
                descripcion=descripcion,
            )

        return gasto, True


def anular_gasto(empresa, usuario, gasto_id, motivo):
    motivo = _texto(motivo, 'el motivo de la anulación', minimo=5, maximo=255)
    with transaction.atomic():
        gasto = Gasto.objects.select_for_update().select_related('metodo_pago').get(pk=gasto_id, empresa=empresa)
        if gasto.estado != Estado.CONFIRMADO:
            raise ValueError('Este gasto ya está anulado.')
        rev_caja, rev_metodo = _revertir_dinero(
            empresa, usuario, gasto, era_entrada=False, concepto=f'Anulación gasto {gasto.numero}')
        gasto.reverso_caja, gasto.reverso_metodo = rev_caja, rev_metodo
        gasto.estado = Estado.ANULADO
        gasto.anulado_por, gasto.fecha_anulacion, gasto.motivo_anulacion = usuario, timezone.now(), motivo
        gasto.save()
        return gasto


# ================================================================ estado de cuenta

def estado_cuenta(empresa, cliente):
    """Resumen para el estado de cuenta del cliente: deudas, saldo a favor y
    línea de tiempo (ingresos y movimientos del saldo a favor)."""
    pendientes = creditos_pendientes(empresa, cliente)
    deuda = sum((c.saldo_pendiente for c in pendientes), CERO)
    favor = saldo_favor(empresa, cliente)
    ingresos = list(IngresoCliente.objects.filter(empresa=empresa, cliente=cliente).select_related('metodo_pago'))
    libro = list(MovimientoSaldoFavor.objects.filter(empresa=empresa, cliente=cliente).select_related('ingreso', 'credito__venta'))
    linea = [{'fecha': i.fecha_registro, 'ingreso': i, 'movimiento': None} for i in ingresos]
    linea += [{'fecha': m.fecha, 'ingreso': None, 'movimiento': m} for m in libro]
    linea.sort(key=lambda x: x['fecha'], reverse=True)
    return {
        'creditos': pendientes, 'deuda': deuda, 'saldo_favor': favor, 'neto': deuda - favor,
        'linea': linea,
        'total_recibido': ingresos and sum((i.valor for i in ingresos if i.estado == Estado.CONFIRMADO), CERO) or CERO,
        'usos': [m for m in libro if m.tipo == MovimientoSaldoFavor.Tipo.USO and not hasattr(m, 'reverso')],
    }

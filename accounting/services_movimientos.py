"""Asientos, comprobantes y conciliación bancaria.

Reglas clave:
* Partida doble: Σ débitos = Σ créditos y > 0.
* Solo cuentas activas con `acepta_movimiento`.
* Período abierto si la config lo exige.
* Origen (modelo, id) único para no duplicar asientos automáticos.
* Anulación genera asiento reverso o marca anulado según estado.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal, InvalidOperation

from django.db import transaction
from django.db.models import Q, Sum
from django.utils import timezone

from .models import (
    AsientoContable,
    ComprobanteContable,
    ConfiguracionContable,
    CuentaContable,
    EstadoAsiento,
    EstadoComprobante,
    EstadoExtracto,
    EstadoPeriodo,
    ExtractoBancario,
    LineaAsiento,
    LineaComprobante,
    LineaExtracto,
    OrigenAsiento,
    PeriodoContable,
    TipoAsiento,
    TipoComprobante,
)
from . import services as base

CERO = Decimal('0')


def _dec(valor, nombre='el valor') -> Decimal:
    if valor is None or valor == '':
        return CERO
    try:
        return Decimal(str(valor).replace(',', '').strip())
    except (InvalidOperation, ValueError) as e:
        raise ValueError(f'{nombre.capitalize()} no es un número válido.') from e


def _cfg(empresa) -> ConfiguracionContable:
    return base.obtener_o_crear_config(empresa)


def _periodo_para_fecha(empresa, fecha: date) -> PeriodoContable | None:
    return PeriodoContable.objects.filter(
        empresa=empresa, anio=fecha.year, mes=fecha.month,
    ).first()


def _validar_periodo(empresa, fecha: date):
    cfg = _cfg(empresa)
    periodo = _periodo_para_fecha(empresa, fecha)
    if cfg.exigir_periodo_abierto:
        if periodo is None:
            # auto-crear período del mes
            periodo = base.crear_periodo(empresa, fecha.year, fecha.month)
        if periodo.estado != EstadoPeriodo.ABIERTO:
            raise ValueError(
                f'El período {periodo.etiqueta} está {periodo.get_estado_display().lower()}. '
                'No se pueden registrar asientos.'
            )
    if not cfg.permitir_asientos_futuros and fecha > date.today():
        raise ValueError('No se permiten asientos con fecha futura.')
    return periodo


def _siguiente_numero_asiento(empresa) -> tuple[int, str]:
    cfg = ConfiguracionContable.objects.select_for_update().get(pk=_cfg(empresa).pk)
    n = cfg.siguiente_numero_asiento or 1
    completo = f'{cfg.prefijo_asiento or "AS"}-{n:06d}'
    cfg.siguiente_numero_asiento = n + 1
    cfg.save(update_fields=['siguiente_numero_asiento', 'fecha_actualizacion'])
    return n, completo


def _validar_lineas(empresa, lineas_raw: list[dict]) -> list[dict]:
    if not lineas_raw or len(lineas_raw) < 2:
        raise ValueError('Un asiento requiere al menos dos líneas (débito y crédito).')
    normalizadas = []
    total_d = CERO
    total_c = CERO
    for i, raw in enumerate(lineas_raw):
        cuenta_id = raw.get('cuenta') or raw.get('cuenta_id')
        if not cuenta_id:
            raise ValueError(f'Línea {i + 1}: falta la cuenta contable.')
        cuenta = CuentaContable.objects.filter(
            pk=cuenta_id, empresa=empresa, activa=True,
        ).first()
        if not cuenta:
            raise ValueError(f'Línea {i + 1}: cuenta no encontrada o inactiva.')
        if not cuenta.acepta_movimiento:
            raise ValueError(
                f'Línea {i + 1}: la cuenta {cuenta.codigo} no acepta movimiento '
                '(use una cuenta auxiliar).'
            )
        debito = _dec(raw.get('debito'), 'débito')
        credito = _dec(raw.get('credito'), 'crédito')
        if debito < 0 or credito < 0:
            raise ValueError(f'Línea {i + 1}: importes negativos no permitidos.')
        if debito > 0 and credito > 0:
            raise ValueError(f'Línea {i + 1}: no puede tener débito y crédito a la vez.')
        if debito == 0 and credito == 0:
            continue  # línea vacía omitida
        total_d += debito
        total_c += credito
        normalizadas.append({
            'cuenta': cuenta,
            'debito': debito,
            'credito': credito,
            'descripcion': (raw.get('descripcion') or '').strip().upper()[:255],
            'orden': i,
        })
    if len(normalizadas) < 2:
        raise ValueError('Se requieren al menos dos líneas con importe.')
    if total_d != total_c:
        raise ValueError(
            f'El asiento no cuadra: débitos {total_d:,.2f} ≠ créditos {total_c:,.2f}.'
        )
    if total_d <= 0:
        raise ValueError('El total del asiento debe ser mayor a cero.')
    return normalizadas


@transaction.atomic
def crear_asiento(
    empresa,
    usuario,
    *,
    fecha,
    concepto,
    lineas,
    tipo=TipoAsiento.MANUAL,
    origen=OrigenAsiento.MANUAL,
    origen_modelo='',
    origen_id=None,
    referencia='',
    contabilizar=True,
) -> AsientoContable:
    if isinstance(fecha, str):
        fecha = date.fromisoformat(fecha[:10])
    concepto = (concepto or '').strip().upper()
    if not concepto:
        raise ValueError('El concepto del asiento es obligatorio.')

    # Idempotencia por origen
    if origen_id is not None and origen_modelo:
        existente = AsientoContable.objects.filter(
            empresa=empresa,
            origen=origen,
            origen_modelo=origen_modelo,
            origen_id=origen_id,
        ).exclude(estado=EstadoAsiento.ANULADO).first()
        if existente:
            return existente

    periodo = _validar_periodo(empresa, fecha)
    lineas_ok = _validar_lineas(empresa, lineas)
    total = sum((l['debito'] for l in lineas_ok), CERO)
    numero, completo = _siguiente_numero_asiento(empresa)

    asiento = AsientoContable.objects.create(
        empresa=empresa,
        periodo=periodo,
        numero=numero,
        numero_completo=completo,
        fecha=fecha,
        tipo=tipo,
        estado=EstadoAsiento.BORRADOR,
        concepto=concepto[:255],
        referencia=(referencia or '')[:80],
        origen=origen,
        origen_modelo=origen_modelo or '',
        origen_id=origen_id,
        total_debito=total,
        total_credito=total,
        creado_por=usuario,
    )
    LineaAsiento.objects.bulk_create([
        LineaAsiento(
            asiento=asiento,
            cuenta=l['cuenta'],
            debito=l['debito'],
            credito=l['credito'],
            descripcion=l['descripcion'],
            orden=l['orden'],
        )
        for l in lineas_ok
    ])
    if contabilizar:
        contabilizar_asiento(asiento, usuario)
    return asiento


def contabilizar_asiento(asiento: AsientoContable, usuario) -> AsientoContable:
    if asiento.estado == EstadoAsiento.CONTABILIZADO:
        return asiento
    if asiento.estado == EstadoAsiento.ANULADO:
        raise ValueError('No se puede contabilizar un asiento anulado.')
    if asiento.total_debito != asiento.total_credito or asiento.total_debito <= 0:
        raise ValueError('El asiento no está cuadrado.')
    if asiento.lineas.count() < 2:
        raise ValueError('El asiento no tiene líneas suficientes.')
    _validar_periodo(asiento.empresa, asiento.fecha)
    asiento.estado = EstadoAsiento.CONTABILIZADO
    asiento.contabilizado_por = usuario
    asiento.fecha_contabilizacion = timezone.now()
    asiento.save()
    return asiento


@transaction.atomic
def anular_asiento(asiento: AsientoContable, usuario, motivo='') -> AsientoContable:
    if asiento.origen_modelo.startswith('activos.'):
        raise ValueError('Los asientos de activos fijos se controlan desde el registro del activo.')
    if asiento.origen_modelo == 'purchases.Compra':
        from activos.models import Activo
        if Activo.objects.filter(empresa=asiento.empresa, compra_origen__item__compra_id=asiento.origen_id).exists():
            raise ValueError('Anula esta adquisición desde el módulo de Compras para conservar su trazabilidad.')
    if asiento.estado == EstadoAsiento.ANULADO:
        raise ValueError('El asiento ya está anulado.')
    if asiento.estado == EstadoAsiento.CONTABILIZADO:
        # Asiento reverso
        lineas = [
            {
                'cuenta': ln.cuenta_id,
                'debito': ln.credito,
                'credito': ln.debito,
                'descripcion': f'Reverso de {asiento.numero_completo}',
            }
            for ln in asiento.lineas.all()
        ]
        reverso = crear_asiento(
            asiento.empresa,
            usuario,
            fecha=date.today(),
            concepto=f'ANULACIÓN {asiento.numero_completo}: {asiento.concepto}'[:255],
            lineas=lineas,
            tipo=TipoAsiento.AJUSTE,
            origen=OrigenAsiento.MANUAL,
            referencia=asiento.numero_completo,
            contabilizar=True,
        )
        asiento.asiento_reverso = reverso
    asiento.estado = EstadoAsiento.ANULADO
    asiento.anulado_por = usuario
    asiento.fecha_anulacion = timezone.now()
    asiento.motivo_anulacion = (motivo or '')[:255]
    asiento.save()
    if asiento.asiento_reverso_id is None and hasattr(asiento, 'comprobante'):
        pass
    # Anular comprobante vinculado
    try:
        comp = asiento.comprobante
        if comp and comp.estado != EstadoComprobante.ANULADO:
            comp.estado = EstadoComprobante.ANULADO
            comp.save(update_fields=['estado'])
    except ComprobanteContable.DoesNotExist:
        pass
    return asiento


def listar_asientos(empresa, *, q='', estado='', desde=None, hasta=None, origen=''):
    qs = AsientoContable.objects.filter(empresa=empresa).select_related('periodo', 'creado_por')
    if estado:
        qs = qs.filter(estado=estado)
    if origen:
        qs = qs.filter(origen=origen)
    if desde:
        qs = qs.filter(fecha__gte=desde)
    if hasta:
        qs = qs.filter(fecha__lte=hasta)
    if q:
        qs = qs.filter(
            Q(concepto__icontains=q) | Q(numero_completo__icontains=q) | Q(referencia__icontains=q)
        )
    return qs.order_by('-fecha', '-numero')


def registrar_asiento_desde_origen(
    empresa, usuario, *, origen, origen_modelo, origen_id, fecha, concepto, lineas, referencia='',
) -> AsientoContable:
    """API para otros módulos: no duplica si ya existe asiento activo del mismo origen."""
    return crear_asiento(
        empresa, usuario,
        fecha=fecha,
        concepto=concepto,
        lineas=lineas,
        tipo=TipoAsiento.AUTOMATICO,
        origen=origen,
        origen_modelo=origen_modelo,
        origen_id=origen_id,
        referencia=referencia,
        contabilizar=True,
    )


# ---------------------------------------------------------------------------
# Comprobantes
# ---------------------------------------------------------------------------

def _siguiente_numero_comprobante(empresa, tipo: str) -> tuple[int, str]:
    ultimo = (
        ComprobanteContable.objects.filter(empresa=empresa, tipo=tipo)
        .order_by('-numero')
        .values_list('numero', flat=True)
        .first()
    )
    n = (ultimo or 0) + 1
    prefijos = {
        TipoComprobante.INGRESO: 'CI',
        TipoComprobante.EGRESO: 'CE',
        TipoComprobante.DIARIO: 'CD',
        TipoComprobante.NOTA: 'NC',
    }
    return n, f'{prefijos.get(tipo, "CP")}-{n:06d}'


@transaction.atomic
def crear_comprobante(
    empresa, usuario, *, tipo, fecha, concepto, lineas,
    tercero_nombre='', tercero_documento='', observaciones='', contabilizar=True,
) -> ComprobanteContable:
    if tipo not in dict(TipoComprobante.choices):
        raise ValueError('Tipo de comprobante no válido.')
    if isinstance(fecha, str):
        fecha = date.fromisoformat(fecha[:10])
    concepto = (concepto or '').strip().upper()
    if not concepto:
        raise ValueError('El concepto es obligatorio.')
    lineas_ok = _validar_lineas(empresa, lineas)
    total = sum((l['debito'] for l in lineas_ok), CERO)
    numero, completo = _siguiente_numero_comprobante(empresa, tipo)

    comp = ComprobanteContable.objects.create(
        empresa=empresa,
        tipo=tipo,
        numero=numero,
        numero_completo=completo,
        fecha=fecha,
        concepto=concepto[:255],
        tercero_nombre=(tercero_nombre or '')[:200],
        tercero_documento=(tercero_documento or '')[:40],
        valor=total,
        estado=EstadoComprobante.BORRADOR,
        creado_por=usuario,
        observaciones=(observaciones or '')[:2000],
    )
    LineaComprobante.objects.bulk_create([
        LineaComprobante(
            comprobante=comp,
            cuenta=l['cuenta'],
            debito=l['debito'],
            credito=l['credito'],
            descripcion=l['descripcion'],
            orden=l['orden'],
        )
        for l in lineas_ok
    ])
    if contabilizar:
        asiento = crear_asiento(
            empresa, usuario,
            fecha=fecha,
            concepto=f'{completo}: {concepto}'[:255],
            lineas=[
                {
                    'cuenta': l['cuenta'].pk,
                    'debito': l['debito'],
                    'credito': l['credito'],
                    'descripcion': l['descripcion'],
                }
                for l in lineas_ok
            ],
            tipo=TipoAsiento.COMPROBANTE,
            origen=OrigenAsiento.COMPROBANTE,
            origen_modelo='accounting.ComprobanteContable',
            origen_id=comp.pk,
            referencia=completo,
            contabilizar=True,
        )
        comp.asiento = asiento
        comp.estado = EstadoComprobante.CONTABILIZADO
        comp.save(update_fields=['asiento', 'estado'])
    return comp


def listar_comprobantes(empresa, *, q='', tipo='', estado=''):
    qs = ComprobanteContable.objects.filter(empresa=empresa).select_related('asiento')
    if tipo:
        qs = qs.filter(tipo=tipo)
    if estado:
        qs = qs.filter(estado=estado)
    if q:
        qs = qs.filter(
            Q(concepto__icontains=q) | Q(numero_completo__icontains=q)
            | Q(tercero_nombre__icontains=q)
        )
    return qs.order_by('-fecha', '-numero')


def anular_comprobante(comprobante: ComprobanteContable, usuario, motivo='') -> ComprobanteContable:
    if comprobante.estado == EstadoComprobante.ANULADO:
        raise ValueError('El comprobante ya está anulado.')
    if comprobante.asiento_id and comprobante.asiento.estado != EstadoAsiento.ANULADO:
        anular_asiento(comprobante.asiento, usuario, motivo=motivo or f'Anulación comprobante {comprobante.numero_completo}')
    comprobante.estado = EstadoComprobante.ANULADO
    comprobante.save(update_fields=['estado'])
    return comprobante


# ---------------------------------------------------------------------------
# Conciliación bancaria
# ---------------------------------------------------------------------------

@transaction.atomic
def crear_extracto(
    empresa, usuario, *, metodo_pago_id, fecha_inicio, fecha_fin,
    saldo_inicial=0, saldo_final=0, notas='',
) -> ExtractoBancario:
    from company.models import PaymentMethod

    if isinstance(fecha_inicio, str):
        fecha_inicio = date.fromisoformat(fecha_inicio[:10])
    if isinstance(fecha_fin, str):
        fecha_fin = date.fromisoformat(fecha_fin[:10])
    if fecha_fin < fecha_inicio:
        raise ValueError('La fecha fin no puede ser anterior a la fecha inicio.')
    metodo = PaymentMethod.objects.filter(pk=metodo_pago_id).first()
    if not metodo:
        raise ValueError('Método de pago / cuenta bancaria no encontrado.')
    # Verificar que pertenece a la empresa
    company = metodo.company
    if hasattr(company, 'empresa_id') and company.empresa_id != empresa.id:
        raise ValueError('La cuenta bancaria no pertenece a esta empresa.')
    return ExtractoBancario.objects.create(
        empresa=empresa,
        metodo_pago=metodo,
        fecha_inicio=fecha_inicio,
        fecha_fin=fecha_fin,
        saldo_inicial=_dec(saldo_inicial),
        saldo_final=_dec(saldo_final),
        estado=EstadoExtracto.BORRADOR,
        notas=(notas or '')[:2000],
        creado_por=usuario,
    )


def agregar_linea_extracto(extracto, *, fecha, descripcion, valor, referencia='') -> LineaExtracto:
    if extracto.estado == EstadoExtracto.CONCILIADO:
        raise ValueError('El extracto ya está conciliado; no se pueden agregar líneas.')
    if isinstance(fecha, str):
        fecha = date.fromisoformat(fecha[:10])
    return LineaExtracto.objects.create(
        extracto=extracto,
        fecha=fecha,
        descripcion=(descripcion or '').strip().upper()[:255] or 'MOVIMIENTO',
        valor=_dec(valor),
        referencia=(referencia or '')[:80],
        orden=extracto.lineas.count(),
    )


def movimientos_tesoreria_periodo(extracto):
    """Movimientos de libro de tesorería en el rango del extracto."""
    from company.models import MovimientoMetodoPago

    return MovimientoMetodoPago.objects.filter(
        metodo=extracto.metodo_pago,
        fecha__gte=extracto.fecha_inicio,
        fecha__lte=extracto.fecha_fin,
    ).order_by('fecha')


def sugerencias_conciliacion(linea: LineaExtracto):
    """Busca movimientos de tesorería o líneas de asiento con mismo valor y fecha cercana."""
    from company.models import MovimientoMetodoPago

    extracto = linea.extracto
    valor_abs = abs(linea.valor)
    candidatos_tes = MovimientoMetodoPago.objects.filter(
        metodo=extracto.metodo_pago,
        valor=valor_abs,
        fecha__gte=extracto.fecha_inicio,
        fecha__lte=extracto.fecha_fin,
    ).exclude(
        id__in=LineaExtracto.objects.filter(
            extracto=extracto, movimiento_tesoreria__isnull=False,
        ).values_list('movimiento_tesoreria_id', flat=True),
    )[:10]

    # Líneas de asiento contabilizadas en cuentas típicas de banco (sin vínculo previo)
    candidatos_asiento = LineaAsiento.objects.filter(
        asiento__empresa=extracto.empresa,
        asiento__estado=EstadoAsiento.CONTABILIZADO,
        asiento__fecha__gte=extracto.fecha_inicio,
        asiento__fecha__lte=extracto.fecha_fin,
    ).filter(
        Q(debito=valor_abs) | Q(credito=valor_abs),
    ).exclude(
        id__in=LineaExtracto.objects.filter(
            extracto=extracto, linea_asiento__isnull=False,
        ).values_list('linea_asiento_id', flat=True),
    ).select_related('cuenta', 'asiento')[:10]
    return list(candidatos_tes), list(candidatos_asiento)


@transaction.atomic
def conciliar_linea(linea: LineaExtracto, *, movimiento_id=None, linea_asiento_id=None) -> LineaExtracto:
    if linea.conciliado:
        raise ValueError('La línea ya está conciliada.')
    if not movimiento_id and not linea_asiento_id:
        raise ValueError('Indica un movimiento de tesorería o una línea de asiento.')
    if movimiento_id:
        from company.models import MovimientoMetodoPago
        mov = MovimientoMetodoPago.objects.filter(
            pk=movimiento_id, metodo=linea.extracto.metodo_pago,
        ).first()
        if not mov:
            raise ValueError('Movimiento de tesorería no encontrado.')
        if abs(mov.valor) != abs(linea.valor):
            raise ValueError('El valor del movimiento no coincide con la línea del extracto.')
        linea.movimiento_tesoreria = mov
    if linea_asiento_id:
        la = LineaAsiento.objects.filter(
            pk=linea_asiento_id,
            asiento__empresa=linea.extracto.empresa,
            asiento__estado=EstadoAsiento.CONTABILIZADO,
        ).first()
        if not la:
            raise ValueError('Línea de asiento no encontrada.')
        linea.linea_asiento = la
    linea.conciliado = True
    linea.fecha_conciliacion = timezone.now()
    linea.save()
    extracto = linea.extracto
    if extracto.estado == EstadoExtracto.BORRADOR:
        extracto.estado = EstadoExtracto.EN_PROCESO
        extracto.save(update_fields=['estado'])
    return linea


def desconciliar_linea(linea: LineaExtracto) -> LineaExtracto:
    if linea.extracto.estado == EstadoExtracto.CONCILIADO:
        raise ValueError('El extracto está cerrado; no se puede desconciliar.')
    linea.conciliado = False
    linea.movimiento_tesoreria = None
    linea.linea_asiento = None
    linea.fecha_conciliacion = None
    linea.save()
    return linea


@transaction.atomic
def auto_conciliar_extracto(extracto: ExtractoBancario) -> int:
    """Empareja por valor exacto y fecha (±3 días) movimientos de tesorería libres."""
    from company.models import MovimientoMetodoPago
    from datetime import timedelta

    hechos = 0
    usados = set(
        LineaExtracto.objects.filter(
            extracto=extracto, movimiento_tesoreria__isnull=False,
        ).values_list('movimiento_tesoreria_id', flat=True)
    )
    for linea in extracto.lineas.filter(conciliado=False):
        desde = linea.fecha - timedelta(days=3)
        hasta = linea.fecha + timedelta(days=3)
        mov = MovimientoMetodoPago.objects.filter(
            metodo=extracto.metodo_pago,
            valor=abs(linea.valor),
            fecha__gte=desde,
            fecha__lte=hasta,
        ).exclude(pk__in=usados).order_by('fecha').first()
        if mov:
            linea.movimiento_tesoreria = mov
            linea.conciliado = True
            linea.fecha_conciliacion = timezone.now()
            linea.save()
            usados.add(mov.pk)
            hechos += 1
    if hechos and extracto.estado == EstadoExtracto.BORRADOR:
        extracto.estado = EstadoExtracto.EN_PROCESO
        extracto.save(update_fields=['estado'])
    return hechos


@transaction.atomic
def cerrar_extracto(extracto: ExtractoBancario, usuario) -> ExtractoBancario:
    pendientes = extracto.lineas.filter(conciliado=False).count()
    if pendientes:
        raise ValueError(
            f'Quedan {pendientes} línea(s) sin conciliar. '
            'Concilia todas antes de cerrar el extracto.'
        )
    extracto.estado = EstadoExtracto.CONCILIADO
    extracto.conciliado_por = usuario
    extracto.fecha_conciliacion = timezone.now()
    extracto.save()
    return extracto


def resumen_procesos(empresa) -> dict:
    hoy = date.today()
    asientos_mes = AsientoContable.objects.filter(
        empresa=empresa, fecha__year=hoy.year, fecha__month=hoy.month,
    ).exclude(estado=EstadoAsiento.ANULADO).count()
    comps = ComprobanteContable.objects.filter(
        empresa=empresa,
    ).exclude(estado=EstadoComprobante.ANULADO).count()
    extractos_abiertos = ExtractoBancario.objects.filter(
        empresa=empresa,
        estado__in=[EstadoExtracto.BORRADOR, EstadoExtracto.EN_PROCESO],
    ).count()
    return {
        'asientos_mes': asientos_mes,
        'comprobantes': comps,
        'extractos_abiertos': extractos_abiertos,
    }

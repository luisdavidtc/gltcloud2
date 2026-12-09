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
from django.db.models import Max, Q, Sum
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
LIMITE_IMPORTE = Decimal('100000000000000')


def _dec(valor, nombre='el valor') -> Decimal:
    if valor is None or valor == '':
        return CERO
    try:
        importe = Decimal(str(valor).replace(',', '').strip())
        if not importe.is_finite() or abs(importe) >= LIMITE_IMPORTE or importe != importe.quantize(Decimal('0.01')):
            raise ValueError('Importe fuera del rango de dos decimales.')
        return importe
    except (InvalidOperation, ValueError) as e:
        raise ValueError(f'{nombre.capitalize()} debe ser un importe válido de hasta dos decimales.') from e


def _cfg(empresa) -> ConfiguracionContable:
    return base.obtener_o_crear_config(empresa)


def _periodo_para_fecha(empresa, fecha: date) -> PeriodoContable | None:
    return PeriodoContable.objects.filter(
        empresa=empresa, anio=fecha.year, mes=fecha.month,
    ).first()


def _validar_periodo(empresa, fecha: date):
    cfg = _cfg(empresa)
    periodo = _periodo_para_fecha(empresa, fecha)
    if periodo is None and cfg.exigir_periodo_abierto:
        periodo = base.crear_periodo(empresa, fecha.year, fecha.month)
    if periodo and periodo.estado != EstadoPeriodo.ABIERTO:
        raise ValueError(
            f'El período {periodo.etiqueta} está {periodo.get_estado_display().lower()}. '
            'No se pueden registrar asientos.'
        )
    if not cfg.permitir_asientos_futuros and fecha > timezone.localdate():
        raise ValueError('No se permiten asientos con fecha futura.')
    return periodo


def _siguiente_numero_asiento(empresa) -> tuple[int, str]:
    cfg = ConfiguracionContable.objects.select_for_update().get(pk=_cfg(empresa).pk)
    ultimo = AsientoContable.objects.filter(empresa=empresa).aggregate(ultimo=Max('numero'))['ultimo']
    n = max(cfg.siguiente_numero_asiento or 1, (ultimo or 0) + 1)
    completo = f'{cfg.prefijo_asiento or "AS"}-{n:06d}'
    cfg.siguiente_numero_asiento = n + 1
    cfg.save(update_fields=['siguiente_numero_asiento', 'fecha_actualizacion'])
    return n, completo


def _validar_lineas(empresa, lineas_raw: list[dict], *, reversa=False, exigir_cuadre=True) -> list[dict]:
    if exigir_cuadre and len(lineas_raw) < 2:
        raise ValueError('Un asiento requiere al menos dos líneas (débito y crédito).')
    normalizadas = []
    total_d = CERO
    total_c = CERO
    for i, raw in enumerate(lineas_raw):
        cuenta_id = raw.get('cuenta') or raw.get('cuenta_id')
        if not cuenta_id:
            raise ValueError(f'Línea {i + 1}: falta la cuenta contable.')
        if not str(cuenta_id).isascii() or not str(cuenta_id).isdigit() or len(str(cuenta_id)) > 18:
            raise ValueError(f'Línea {i + 1}: cuenta contable inválida.')
        cuentas = CuentaContable.objects.filter(pk=cuenta_id, empresa=empresa)
        cuenta = (cuentas if reversa else cuentas.filter(activa=True)).first()
        if not cuenta:
            raise ValueError(f'Línea {i + 1}: cuenta no encontrada o inactiva.')
        if not reversa and not cuenta.acepta_movimiento:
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
    if max(total_d, total_c) >= LIMITE_IMPORTE:
        raise ValueError('El total del documento excede el importe permitido.')
    if not exigir_cuadre:
        return normalizadas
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
    reversa=False,
) -> AsientoContable:
    if isinstance(fecha, str):
        fecha = date.fromisoformat(fecha[:10])
    concepto = (concepto or '').strip().upper()
    if not concepto:
        raise ValueError('El concepto del asiento es obligatorio.')

    type(empresa).objects.select_for_update().get(pk=empresa.pk)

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
    lineas_ok = _validar_lineas(empresa, lineas, reversa=reversa)
    aperturas = AsientoContable.objects.filter(empresa=empresa, tipo=TipoAsiento.APERTURA).exclude(
        estado=EstadoAsiento.ANULADO,
    )
    if tipo == TipoAsiento.APERTURA:
        if aperturas.exists():
            raise ValueError('La empresa ya tiene un asiento de apertura vigente.')
        cuentas_activo = [l['cuenta'].pk for l in lineas_ok if l['cuenta'].clase == '1']
        if LineaAsiento.objects.filter(
            asiento__empresa=empresa, asiento__origen_modelo='activos.apertura', asiento__fecha__lte=fecha,
            asiento__estado=EstadoAsiento.CONTABILIZADO, cuenta_id__in=cuentas_activo,
        ).exists():
            raise ValueError('La apertura incluye cuentas ya registradas por la migración de activos. Separa esos saldos.')
    elif origen_modelo == 'activos.apertura':
        cuentas_activo = [l['cuenta'].pk for l in lineas_ok if l['cuenta'].clase == '1' and l['debito']]
        if LineaAsiento.objects.filter(
            asiento__in=aperturas.filter(fecha__gte=fecha), cuenta_id__in=cuentas_activo,
        ).exists():
            raise ValueError('La cuenta del activo ya figura en la apertura contable para este corte.')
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
        asiento = contabilizar_asiento(asiento, usuario, reversa=reversa)
    return asiento


@transaction.atomic
def contabilizar_asiento(asiento: AsientoContable, usuario, *, reversa=False) -> AsientoContable:
    type(asiento.empresa).objects.select_for_update().get(pk=asiento.empresa_id)
    asiento = AsientoContable.objects.select_for_update().get(pk=asiento.pk)
    if asiento.estado == EstadoAsiento.CONTABILIZADO:
        return asiento
    if asiento.estado == EstadoAsiento.ANULADO:
        raise ValueError('No se puede contabilizar un asiento anulado.')
    if asiento.total_debito != asiento.total_credito or asiento.total_debito <= 0:
        raise ValueError('El asiento no está cuadrado.')
    lineas = _validar_lineas(asiento.empresa, list(asiento.lineas.values(
        'cuenta_id', 'debito', 'credito', 'descripcion',
    )), reversa=reversa)
    if sum((ln['debito'] for ln in lineas), CERO) != asiento.total_debito:
        raise ValueError('Los totales del asiento no coinciden con sus líneas.')
    asiento.periodo = _validar_periodo(asiento.empresa, asiento.fecha)
    asiento.estado = EstadoAsiento.CONTABILIZADO
    asiento.contabilizado_por = usuario
    asiento.fecha_contabilizacion = timezone.now()
    asiento.save()
    return asiento


@transaction.atomic
def anular_asiento(asiento: AsientoContable, usuario, motivo='') -> AsientoContable:
    type(asiento.empresa).objects.select_for_update().get(pk=asiento.empresa_id)
    asiento = AsientoContable.objects.select_for_update().get(pk=asiento.pk)
    from .models import IntegracionContable

    fuente = asiento.origen_modelo.removesuffix('.anulacion')
    if IntegracionContable.objects.filter(empresa=asiento.empresa).filter(
        Q(asiento=asiento) | Q(fuente=fuente, origen_id=asiento.origen_id),
    ).exists():
        raise ValueError('Anula el documento en su módulo de origen para mantener la conciliación.')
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
            fecha=timezone.localdate(),
            concepto=f'ANULACIÓN {asiento.numero_completo}: {asiento.concepto}'[:255],
            lineas=lineas,
            tipo=TipoAsiento.AJUSTE,
            origen=OrigenAsiento.MANUAL,
            referencia=asiento.numero_completo,
            contabilizar=True,
            reversa=True,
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
    empresa, usuario, *, origen, origen_modelo, origen_id, fecha, concepto, lineas, referencia='', reversa=False,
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
        reversa=reversa,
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
    config = _cfg(empresa).numeracion_comprobantes.get(tipo, {})
    numero = max((ultimo or 0) + 1, config.get('siguiente', 1))
    prefijo = config.get('prefijo') or PREFIJOS_COMPROBANTE[tipo]
    return numero, f'{prefijo}-{numero:06d}'


PREFIJOS_COMPROBANTE = {
    TipoComprobante.INGRESO: 'CI',
    TipoComprobante.EGRESO: 'CE',
    TipoComprobante.DIARIO: 'CD',
    TipoComprobante.NOTA: 'NC',
}


@transaction.atomic
def configurar_numeracion_comprobantes(empresa, datos):
    type(empresa).objects.select_for_update().get(pk=empresa.pk)
    cfg = ConfiguracionContable.objects.select_for_update().get(pk=_cfg(empresa).pk)
    numeracion = {}
    mayor_por_tipo = dict(
        ComprobanteContable.objects.filter(empresa=empresa).values('tipo')
        .annotate(ultimo=Max('numero')).values_list('tipo', 'ultimo')
    )
    for tipo in PREFIJOS_COMPROBANTE:
        prefijo = (datos.get(f'prefijo_{tipo}') or '').strip().upper()
        numero = datos.get(f'siguiente_{tipo}', '')
        minimo = mayor_por_tipo.get(tipo, 0) + 1
        if not prefijo.isascii() or not prefijo.isalnum() or len(prefijo) > 10:
            raise ValueError('Cada prefijo debe tener entre 1 y 10 letras o números.')
        if not numero.isascii() or not numero.isdigit() or len(numero) > 9 or int(numero) < minimo:
            raise ValueError(f'El siguiente número de {tipo} debe ser al menos {minimo}.')
        nombre = (datos.get(f'nombre_{tipo}') or TipoComprobante(tipo).label).strip()
        if not nombre or len(nombre) > 80:
            raise ValueError('El nombre de cada tipo debe tener entre 1 y 80 caracteres.')
        numeracion[tipo] = {'prefijo': prefijo, 'siguiente': int(numero), 'nombre': nombre,
                            'activo': datos.get(f'activo_{tipo}') == '1'}
    if len({fila['prefijo'] for fila in numeracion.values()}) != len(numeracion):
        raise ValueError('Cada tipo de comprobante debe usar un prefijo distinto.')
    cfg.numeracion_comprobantes = numeracion
    cfg.save(update_fields=['numeracion_comprobantes', 'fecha_actualizacion'])


def numeracion_comprobantes(empresa):
    cfg = _cfg(empresa).numeracion_comprobantes
    for tipo, etiqueta in TipoComprobante.choices:
        datos = cfg.get(tipo, {})
        siguiente, completo = _siguiente_numero_comprobante(empresa, tipo)
        yield tipo, datos.get('nombre', etiqueta), siguiente, completo.rsplit('-', 1)[0], datos.get('activo', True)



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
    lineas_ok = _validar_lineas(empresa, lineas, exigir_cuadre=contabilizar)
    total = sum((l['debito'] for l in lineas_ok), CERO)
    type(empresa).objects.select_for_update().get(pk=empresa.pk)
    if not _cfg(empresa).numeracion_comprobantes.get(tipo, {}).get('activo', True):
        raise ValueError('Este tipo de comprobante está deshabilitado para nuevos documentos.')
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
        return contabilizar_comprobante(comp, usuario)
    return comp


@transaction.atomic
def editar_comprobante(comp, usuario, *, fecha, concepto, lineas, tercero_nombre='', tercero_documento='',
                       observaciones='', contabilizar=False):
    empresa = comp.empresa
    type(empresa).objects.select_for_update().get(pk=empresa.pk)
    comp = ComprobanteContable.objects.select_for_update().get(pk=comp.pk, empresa=empresa)
    if comp.estado != EstadoComprobante.BORRADOR or comp.asiento_id:
        raise ValueError('Solo se pueden editar comprobantes en borrador.')
    fecha = date.fromisoformat(fecha) if isinstance(fecha, str) else fecha
    concepto = (concepto or '').strip().upper()
    if not concepto:
        raise ValueError('El concepto es obligatorio.')
    lineas_ok = _validar_lineas(empresa, lineas, exigir_cuadre=contabilizar)
    comp.fecha, comp.concepto = fecha, concepto[:255]
    comp.tercero_nombre = tercero_nombre[:200]
    comp.tercero_documento = tercero_documento[:40]
    comp.observaciones = observaciones[:2000]
    comp.valor = sum((ln['debito'] for ln in lineas_ok), CERO)
    comp.save(update_fields=['fecha', 'concepto', 'tercero_nombre', 'tercero_documento', 'observaciones', 'valor'])
    comp.lineas.all().delete()
    LineaComprobante.objects.bulk_create([LineaComprobante(comprobante=comp, **ln) for ln in lineas_ok])
    if contabilizar:
        return contabilizar_comprobante(comp, usuario)
    return comp


@transaction.atomic
def contabilizar_comprobante(comp, usuario):
    empresa = comp.empresa
    type(empresa).objects.select_for_update().get(pk=empresa.pk)
    comp = ComprobanteContable.objects.select_for_update().get(pk=comp.pk, empresa=empresa)
    if comp.estado == EstadoComprobante.CONTABILIZADO:
        return comp
    if comp.estado != EstadoComprobante.BORRADOR or comp.asiento_id:
        raise ValueError('El comprobante no está disponible para contabilizar.')
    lineas = [
        {'cuenta': ln.cuenta_id, 'debito': ln.debito, 'credito': ln.credito, 'descripcion': ln.descripcion}
        for ln in comp.lineas.all()
    ]
    comp.asiento = crear_asiento(
        empresa, usuario, fecha=comp.fecha, concepto=f'{comp.numero_completo}: {comp.concepto}',
        lineas=lineas, tipo=TipoAsiento.COMPROBANTE, origen=OrigenAsiento.COMPROBANTE,
        origen_modelo='accounting.ComprobanteContable', origen_id=comp.pk, referencia=comp.numero_completo,
    )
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


@transaction.atomic
def anular_comprobante(comprobante: ComprobanteContable, usuario, motivo='') -> ComprobanteContable:
    type(comprobante.empresa).objects.select_for_update().get(pk=comprobante.empresa_id)
    comprobante = ComprobanteContable.objects.select_for_update().get(pk=comprobante.pk)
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


def pagos_convenio_pendientes(empresa):
    from sales.models import Sale, SalePayment

    return SalePayment.objects.filter(
        venta__empresa=empresa, venta__estado=Sale.Estado.COMPLETADA,
        tercero_convenio__isnull=False, extracto_convenio__isnull=True,
    )


@transaction.atomic
def conciliar_convenios(linea, pagos_ids, linea_asiento_id):
    from sales.models import Sale
    from .integraciones import _liquidez

    linea = LineaExtracto.objects.select_for_update().select_related('extracto__metodo_pago').get(pk=linea.pk)
    if linea.conciliado or linea.extracto.estado == EstadoExtracto.CONCILIADO or linea.valor <= 0:
        raise ValueError('Selecciona un abono pendiente en un extracto abierto.')
    id_debito = str(linea_asiento_id or '')
    if not pagos_ids or not id_debito.isascii() or not id_debito.isdecimal() or len(id_debito) > 18:
        raise ValueError('Selecciona los pagos y el débito bancario de un asiento contabilizado.')
    empresa = linea.extracto.empresa
    pendientes = pagos_convenio_pendientes(empresa).filter(pk__in=pagos_ids)
    ventas_ids = list(pendientes.order_by().values_list('venta_id', flat=True))
    list(Sale.objects.filter(pk__in=ventas_ids).order_by('pk').select_for_update())
    pagos = list(pendientes.select_for_update(of=('self',)).order_by('pk'))
    if (
        len(pagos) != len(set(pagos_ids)) or sum((p.valor for p in pagos), CERO) != linea.valor
        or len({p.tercero_convenio_id for p in pagos}) != 1
    ):
        raise ValueError('Los pagos pendientes deben corresponder al mismo tercero y sumar el abono exacto.')
    metodo = linea.extracto.metodo_pago
    cuenta_banco = _liquidez(_cfg(empresa), metodo)
    if metodo.es_convenio or metodo.afecta_caja or metodo.codigo in ('efectivo', 'caja-mayor') or not cuenta_banco:
        raise ValueError('El extracto debe corresponder a la cuenta bancaria que recibió la transferencia.')
    debito = LineaAsiento.objects.select_for_update(of=('self',)).filter(
        pk=linea_asiento_id, asiento__empresa=empresa, asiento__estado=EstadoAsiento.CONTABILIZADO,
        cuenta_id=cuenta_banco, debito=linea.valor,
    ).first()
    if not debito or LineaExtracto.objects.filter(linea_asiento__asiento_id=debito.asiento_id).exists():
        raise ValueError('El asiento debe tener un débito al banco por el abono exacto y estar libre.')
    por_cuenta = {}
    for p in pagos:
        por_cuenta[p.cuenta_convenio_id] = por_cuenta.get(p.cuenta_convenio_id, CERO) + p.valor
    creditos = debito.asiento.lineas.filter(credito__gt=0).values('cuenta_id').annotate(total=Sum('credito'))
    if dict((c['cuenta_id'], c['total']) for c in creditos) != por_cuenta:
        raise ValueError('Los créditos del asiento deben cancelar las cuentas puente de los pagos seleccionados.')
    conciliada = conciliar_linea(linea, linea_asiento_id=debito.pk)
    pagos_convenio_pendientes(empresa).filter(pk__in=pagos_ids).update(extracto_convenio=conciliada)
    return conciliada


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


@transaction.atomic
def desconciliar_linea(linea: LineaExtracto) -> LineaExtracto:
    linea = LineaExtracto.objects.select_for_update().get(pk=linea.pk)
    if linea.extracto.estado == EstadoExtracto.CONCILIADO:
        raise ValueError('El extracto está cerrado; no se puede desconciliar.')
    linea.pagos_convenio.update(extracto_convenio=None)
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

"""Lógica de negocio del módulo de Nómina Electrónica.

No mueve dinero directamente: delega en `ingresos_egresos.services` para
registrar gastos y así respetar el principio de un solo libro de caja/tesorería.
"""

from datetime import date
import re
from decimal import Decimal, ROUND_HALF_UP
from calendar import monthrange

from django.db import transaction
from django.db.models import Q, Sum
from django.utils import timezone

from .models import (
    AnticipoNomina, ConceptoNomina, Contrato, DetalleLiquidacion, Empleado,
    EstadoAnticipo, EstadoEmpleado, EstadoLiquidacion, EstadoPeriodo,
    Liquidacion, Novedad, PeriodoNomina, TipoAnticipo, TipoConcepto,
    TipoContrato, TipoDocumento, TipoPeriodo,
)

CERO = Decimal('0')
DOS = Decimal('0.01')

CONCEPTOS_SISTEMA = [
    ('SALARIO', 'Salario básico', TipoConcepto.DEVENGADO, 10),
    ('AUX_TRANSP', 'Auxilio de transporte', TipoConcepto.DEVENGADO, 20),
    ('HED', 'Hora extra diurna', TipoConcepto.DEVENGADO, 30),
    ('HEN', 'Hora extra nocturna', TipoConcepto.DEVENGADO, 40),
    ('HEFD', 'Hora extra festiva diurna', TipoConcepto.DEVENGADO, 50),
    ('BONO', 'Bonificación', TipoConcepto.DEVENGADO, 60),
    ('COMISION', 'Comisión', TipoConcepto.DEVENGADO, 70),
    ('OTRO_DEV', 'Otro devengado', TipoConcepto.DEVENGADO, 90),
    ('SALUD', 'Aporte salud empleado', TipoConcepto.DEDUCCION, 100),
    ('PENSION', 'Aporte pensión empleado', TipoConcepto.DEDUCCION, 110),
    ('ANTICIPO', 'Descuento anticipo de nómina', TipoConcepto.DEDUCCION, 120),
    ('RET_FUENTE', 'Retención en la fuente', TipoConcepto.DEDUCCION, 130),
    ('OTRO_DED', 'Otra deducción', TipoConcepto.DEDUCCION, 190),
]


def _redondear(valor):
    return Decimal(valor).quantize(DOS, rounding=ROUND_HALF_UP)


def asegurar_conceptos_sistema(empresa):
    """Crea los conceptos de sistema si no existen."""
    for codigo, nombre, tipo, orden in CONCEPTOS_SISTEMA:
        ConceptoNomina.objects.get_or_create(
            empresa=empresa, codigo=codigo,
            defaults={'nombre': nombre, 'tipo': tipo, 'es_sistema': True, 'orden': orden},
        )


def concepto(empresa, codigo):
    asegurar_conceptos_sistema(empresa)
    return ConceptoNomina.objects.filter(empresa=empresa, codigo=codigo).first()


# ---------------------------------------------------------------------------
# Empleados
# ---------------------------------------------------------------------------

def listar_empleados(empresa, *, q='', estado=''):
    qs = Empleado.objects.filter(empresa=empresa)
    if estado in dict(EstadoEmpleado.choices):
        qs = qs.filter(estado=estado)
    if q:
        qs = qs.filter(
            Q(nombres__icontains=q) | Q(apellidos__icontains=q)
            | Q(documento__icontains=q) | Q(cargo__icontains=q)
        )
    return qs.select_related()


def crear_empleado(empresa, usuario, datos):
    documento = (datos.get('documento') or '').strip()
    if not documento:
        raise ValueError('El número de documento es obligatorio.')
    if Empleado.objects.filter(empresa=empresa, documento=documento).exists():
        raise ValueError(f'Ya existe un empleado con documento {documento}.')
    nombres = (datos.get('nombres') or '').strip()
    apellidos = (datos.get('apellidos') or '').strip()
    if not nombres or not apellidos:
        raise ValueError('Nombres y apellidos son obligatorios.')
    emp = Empleado.objects.create(
        empresa=empresa,
        tipo_documento=datos.get('tipo_documento') or TipoDocumento.CC,
        documento=documento,
        nombres=nombres,
        apellidos=apellidos,
        email=(datos.get('email') or '').strip(),
        telefono=(datos.get('telefono') or '').strip(),
        direccion=(datos.get('direccion') or '').strip(),
        ciudad=(datos.get('ciudad') or '').strip(),
        fecha_nacimiento=_parse_fecha(datos.get('fecha_nacimiento')),
        cargo=(datos.get('cargo') or '').strip(),
        centro_costo=(datos.get('centro_costo') or '').strip(),
        cuenta_bancaria=(datos.get('cuenta_bancaria') or '').strip(),
        banco=(datos.get('banco') or '').strip(),
        tipo_cuenta=(datos.get('tipo_cuenta') or '').strip(),
        estado=datos.get('estado') or EstadoEmpleado.ACTIVO,
        fecha_ingreso=_parse_fecha(datos.get('fecha_ingreso')) or date.today(),
        observaciones=(datos.get('observaciones') or '').strip(),
        creado_por=usuario,
    )
    return emp


def actualizar_empleado(empleado, datos):
    documento = (datos.get('documento') or '').strip()
    if documento and documento != empleado.documento:
        if Empleado.objects.filter(empresa=empleado.empresa, documento=documento).exclude(pk=empleado.pk).exists():
            raise ValueError(f'Ya existe un empleado con documento {documento}.')
        empleado.documento = documento
    for campo in (
        'tipo_documento', 'nombres', 'apellidos', 'email', 'telefono', 'direccion',
        'ciudad', 'cargo', 'centro_costo', 'cuenta_bancaria', 'banco', 'tipo_cuenta',
        'estado', 'observaciones',
    ):
        if campo in datos and datos[campo] is not None:
            setattr(empleado, campo, (datos[campo] or '').strip() if isinstance(datos[campo], str) else datos[campo])
    if 'fecha_nacimiento' in datos:
        empleado.fecha_nacimiento = _parse_fecha(datos.get('fecha_nacimiento'))
    if 'fecha_ingreso' in datos:
        empleado.fecha_ingreso = _parse_fecha(datos.get('fecha_ingreso'))
    if 'fecha_retiro' in datos:
        empleado.fecha_retiro = _parse_fecha(datos.get('fecha_retiro'))
    if empleado.estado == EstadoEmpleado.RETIRADO and not empleado.fecha_retiro:
        empleado.fecha_retiro = date.today()
    empleado.save()
    return empleado


def _parse_fecha(texto):
    if not texto:
        return None
    if isinstance(texto, date):
        return texto
    try:
        return date.fromisoformat(str(texto).strip()[:10])
    except ValueError:
        return None


# ---------------------------------------------------------------------------
# Contratos
# ---------------------------------------------------------------------------

def crear_contrato(empleado, usuario, datos):
    salario = _decimal(datos.get('salario_base'), 'el salario base')
    if salario <= 0:
        raise ValueError('El salario base debe ser mayor a cero.')
    fecha_inicio = _parse_fecha(datos.get('fecha_inicio'))
    if not fecha_inicio:
        raise ValueError('La fecha de inicio del contrato es obligatoria.')
    tipo = datos.get('tipo') or TipoContrato.INDEFINIDO
    if tipo not in dict(TipoContrato.choices):
        raise ValueError('Tipo de contrato no válido.')
    # Desactivar contratos previos si se marca como activo
    activo = datos.get('activo', True)
    if isinstance(activo, str):
        activo = activo.lower() in ('1', 'true', 'on', 'si', 'sí')
    if activo:
        Contrato.objects.filter(empleado=empleado, activo=True).update(activo=False)
    return Contrato.objects.create(
        empleado=empleado,
        tipo=tipo,
        salario_base=salario,
        auxilio_transporte=_decimal(datos.get('auxilio_transporte'), default=CERO),
        fecha_inicio=fecha_inicio,
        fecha_fin=_parse_fecha(datos.get('fecha_fin')),
        activo=activo,
        eps=(datos.get('eps') or '').strip(),
        fondo_pension=(datos.get('fondo_pension') or '').strip(),
        caja_compensacion=(datos.get('caja_compensacion') or '').strip(),
        arl=(datos.get('arl') or '').strip(),
        nivel_riesgo=(datos.get('nivel_riesgo') or '').strip(),
        porcentaje_salud_empleado=_decimal(datos.get('porcentaje_salud_empleado'), default=Decimal('4.00')),
        porcentaje_pension_empleado=_decimal(datos.get('porcentaje_pension_empleado'), default=Decimal('4.00')),
        observaciones=(datos.get('observaciones') or '').strip(),
        creado_por=usuario,
    )


def _decimal(valor, nombre='el valor', default=None):
    if valor is None or valor == '':
        if default is not None:
            return default
        raise ValueError(f'Debe indicar {nombre}.')
    texto = str(valor).strip().replace(' ', '').replace('$', '')
    # Formato colombiano: 1.500.000,50 → 1500000.50
    if re.search(r',\d{1,2}$', texto):
        texto = texto.replace('.', '').replace(',', '.')
    else:
        # Miles con punto sin decimales: 1.500.000
        if texto.count('.') > 1:
            texto = texto.replace('.', '')
        # Miles con coma: 1,500,000
        elif texto.count(',') > 1:
            texto = texto.replace(',', '')
    try:
        d = Decimal(texto)
    except Exception:
        raise ValueError(f'{nombre.capitalize()} no es un número válido ({valor!r}).')
    return _redondear(d)


# ---------------------------------------------------------------------------
# Anticipos (vinculados a Gasto)
# ---------------------------------------------------------------------------

def registrar_anticipo_desde_gasto(empresa, usuario, gasto, empleado, tipo=TipoAnticipo.ANTICIPO, descripcion=''):
    """Crea el registro de anticipo vinculado a un Gasto ya confirmado.

    No mueve dinero: el Gasto ya lo hizo.
    """
    if gasto.estado != 'confirmado':
        raise ValueError('Solo se pueden vincular gastos confirmados.')
    if hasattr(gasto, 'anticipo_nomina') and gasto.anticipo_nomina:
        return gasto.anticipo_nomina  # idempotente
    if empleado.empresa_id != empresa.id:
        raise ValueError('El empleado no pertenece a esta empresa.')
    if tipo not in dict(TipoAnticipo.choices):
        tipo = TipoAnticipo.ANTICIPO
    return AnticipoNomina.objects.create(
        empresa=empresa,
        empleado=empleado,
        gasto=gasto,
        tipo=tipo,
        valor=gasto.valor,
        fecha=gasto.fecha,
        descripcion=descripcion or gasto.descripcion,
        estado=EstadoAnticipo.PENDIENTE,
        registrado_por=usuario,
    )


def anticipos_pendientes(empleado):
    return AnticipoNomina.objects.filter(
        empleado=empleado, estado=EstadoAnticipo.PENDIENTE,
    ).select_related('gasto')


def historial_empleado(empleado):
    """Resumen del historial de un empleado: anticipos, liquidaciones, novedades."""
    anticipos = list(
        AnticipoNomina.objects.filter(empleado=empleado)
        .select_related('gasto', 'liquidacion')
        .order_by('-fecha', '-id')[:50]
    )
    liquidaciones = list(
        Liquidacion.objects.filter(empleado=empleado)
        .select_related('periodo', 'gasto')
        .order_by('-periodo__anio', '-periodo__mes')[:24]
    )
    novedades = list(
        Novedad.objects.filter(empleado=empleado)
        .select_related('concepto')
        .order_by('-fecha')[:30]
    )
    pendientes = anticipos_pendientes(empleado)
    total_pendiente = sum((a.valor for a in pendientes), CERO)
    return {
        'anticipos': anticipos,
        'liquidaciones': liquidaciones,
        'novedades': novedades,
        'anticipos_pendientes': list(pendientes),
        'total_anticipos_pendientes': total_pendiente,
    }


# ---------------------------------------------------------------------------
# Períodos
# ---------------------------------------------------------------------------

def crear_periodo(empresa, anio, mes, tipo_periodo=TipoPeriodo.MENSUAL, numero_periodo=1):
    anio, mes = int(anio), int(mes)
    if not (1 <= mes <= 12):
        raise ValueError('Mes inválido.')
    ultimo = monthrange(anio, mes)[1]
    if tipo_periodo == TipoPeriodo.MENSUAL:
        fecha_inicio = date(anio, mes, 1)
        fecha_fin = date(anio, mes, ultimo)
        numero_periodo = 1
    elif tipo_periodo == TipoPeriodo.QUINCENAL:
        if numero_periodo == 1:
            fecha_inicio = date(anio, mes, 1)
            fecha_fin = date(anio, mes, 15)
        else:
            numero_periodo = 2
            fecha_inicio = date(anio, mes, 16)
            fecha_fin = date(anio, mes, ultimo)
    else:
        # Semanal simplificado: se usan fechas explícitas si se pasan
        fecha_inicio = date(anio, mes, 1)
        fecha_fin = date(anio, mes, min(7, ultimo))

    periodo, creado = PeriodoNomina.objects.get_or_create(
        empresa=empresa, anio=anio, mes=mes,
        tipo_periodo=tipo_periodo, numero_periodo=numero_periodo,
        defaults={'fecha_inicio': fecha_inicio, 'fecha_fin': fecha_fin},
    )
    return periodo, creado


# ---------------------------------------------------------------------------
# Liquidación
# ---------------------------------------------------------------------------

def calcular_liquidacion(empresa, usuario, periodo, empleado):
    """Calcula (o recalcula) la liquidación de un empleado en un período.

    Devengados: salario proporcional + auxilio + novedades de tipo devengado.
    Deducciones: salud, pensión + novedades deducción + anticipos pendientes.
    """
    if periodo.estado == EstadoPeriodo.LIQUIDADO:
        raise ValueError('El período ya está liquidado y no se puede recalcular.')
    contrato = empleado.contrato_vigente()
    if contrato is None:
        raise ValueError(f'{empleado.nombre_completo} no tiene contrato activo.')

    asegurar_conceptos_sistema(empresa)

    with transaction.atomic():
        liq, _ = Liquidacion.objects.get_or_create(
            periodo=periodo, empleado=empleado,
            defaults={
                'empresa': empresa,
                'contrato': contrato,
                'estado': EstadoLiquidacion.BORRADOR,
            },
        )
        if liq.estado == EstadoLiquidacion.PAGADA:
            raise ValueError('Esta liquidación ya fue pagada.')
        if liq.estado == EstadoLiquidacion.ANULADA:
            liq.estado = EstadoLiquidacion.BORRADOR
            liq.save(update_fields=['estado'])

        # Limpiar detalles previos
        liq.detalles.all().delete()

        detalles = []
        total_dev = CERO
        total_ded = CERO

        # Salario básico (proporcional al período si es quincenal)
        salario = contrato.salario_base
        if periodo.tipo_periodo == TipoPeriodo.QUINCENAL:
            salario = _redondear(salario / 2)
        elif periodo.tipo_periodo == TipoPeriodo.SEMANAL:
            salario = _redondear(salario / Decimal('4.33'))

        c_salario = concepto(empresa, 'SALARIO')
        detalles.append(DetalleLiquidacion(
            liquidacion=liq, concepto=c_salario, tipo=TipoConcepto.DEVENGADO,
            cantidad=1, valor_unitario=salario, valor=salario, orden=10,
        ))
        total_dev += salario

        # Auxilio de transporte
        aux = contrato.auxilio_transporte
        if periodo.tipo_periodo == TipoPeriodo.QUINCENAL:
            aux = _redondear(aux / 2)
        if aux > 0:
            c_aux = concepto(empresa, 'AUX_TRANSP')
            detalles.append(DetalleLiquidacion(
                liquidacion=liq, concepto=c_aux, tipo=TipoConcepto.DEVENGADO,
                cantidad=1, valor_unitario=aux, valor=aux, orden=20,
            ))
            total_dev += aux

        # Novedades del período no aplicadas
        novedades = Novedad.objects.filter(
            empleado=empleado, liquidacion__isnull=True,
            fecha__gte=periodo.fecha_inicio, fecha__lte=periodo.fecha_fin,
        ).select_related('concepto')
        for nov in novedades:
            detalles.append(DetalleLiquidacion(
                liquidacion=liq, concepto=nov.concepto, tipo=nov.concepto.tipo,
                cantidad=nov.cantidad, valor_unitario=nov.valor_unitario,
                valor=nov.valor_total, descripcion=nov.descripcion, orden=nov.concepto.orden or 50,
            ))
            if nov.concepto.tipo == TipoConcepto.DEVENGADO:
                total_dev += nov.valor_total
            else:
                total_ded += nov.valor_total
            nov.liquidacion = liq
            nov.periodo = periodo
            nov.save(update_fields=['liquidacion', 'periodo'])

        # Aportes salud y pensión (sobre salario base del período)
        base_aportes = salario
        pct_salud = contrato.porcentaje_salud_empleado or Decimal('4')
        pct_pension = contrato.porcentaje_pension_empleado or Decimal('4')
        val_salud = _redondear(base_aportes * pct_salud / 100)
        val_pension = _redondear(base_aportes * pct_pension / 100)
        if val_salud > 0:
            c = concepto(empresa, 'SALUD')
            detalles.append(DetalleLiquidacion(
                liquidacion=liq, concepto=c, tipo=TipoConcepto.DEDUCCION,
                cantidad=1, valor_unitario=val_salud, valor=val_salud, orden=100,
            ))
            total_ded += val_salud
        if val_pension > 0:
            c = concepto(empresa, 'PENSION')
            detalles.append(DetalleLiquidacion(
                liquidacion=liq, concepto=c, tipo=TipoConcepto.DEDUCCION,
                cantidad=1, valor_unitario=val_pension, valor=val_pension, orden=110,
            ))
            total_ded += val_pension

        # Anticipos pendientes
        anticipos = list(anticipos_pendientes(empleado))
        total_ant = sum((a.valor for a in anticipos), CERO)
        if total_ant > 0:
            c_ant = concepto(empresa, 'ANTICIPO')
            detalles.append(DetalleLiquidacion(
                liquidacion=liq, concepto=c_ant, tipo=TipoConcepto.DEDUCCION,
                cantidad=1, valor_unitario=total_ant, valor=total_ant,
                descripcion=f'{len(anticipos)} anticipo(s) pendiente(s)', orden=120,
            ))
            total_ded += total_ant
            for a in anticipos:
                a.estado = EstadoAnticipo.DESCONTADO
                a.liquidacion = liq
                a.save(update_fields=['estado', 'liquidacion'])

        neto = total_dev - total_ded
        if neto < 0:
            neto = CERO

        DetalleLiquidacion.objects.bulk_create(detalles)

        liq.contrato = contrato
        liq.total_devengado = total_dev
        liq.total_deducciones = total_ded
        liq.total_anticipos = total_ant
        liq.neto_pagar = neto
        liq.estado = EstadoLiquidacion.CALCULADA
        liq.calculado_por = usuario
        liq.fecha_calculo = timezone.now()
        liq.save()
        return liq


def pagar_liquidacion(empresa, usuario, liquidacion, metodo_id, fecha=None, observaciones=''):
    """Registra el pago de una liquidación creando un Gasto vinculado.

    El dinero sale por el mecanismo estándar de egresos.
    """
    from ingresos_egresos import services as egresos_svc
    from ingresos_egresos.models import CategoriaGasto

    if liquidacion.estado != EstadoLiquidacion.CALCULADA:
        raise ValueError('Solo se pueden pagar liquidaciones en estado Calculada.')
    if liquidacion.neto_pagar <= 0:
        raise ValueError('El neto a pagar debe ser mayor a cero.')

    cat = CategoriaGasto.objects.filter(
        empresa=empresa, nombre__iexact='Nómina y honorarios', activo=True,
    ).first()
    if cat is None:
        cat, _ = CategoriaGasto.objects.get_or_create(
            empresa=empresa, nombre='Nómina y honorarios', defaults={'activo': True},
        )

    # Normalizar fecha: el formulario envía string ISO; registrar_gasto exige date
    if isinstance(fecha, str):
        fecha = fecha.strip()[:10] or None
        if fecha:
            try:
                fecha = date.fromisoformat(fecha)
            except ValueError:
                raise ValueError('La fecha de pago no es válida.')
        else:
            fecha = None
    fecha = fecha or date.today()
    descripcion = (
        f'Liquidación nómina {liquidacion.empleado.nombre_completo} · '
        f'{liquidacion.periodo}'
    )
    referencia = f'LIQ-{liquidacion.pk}-{liquidacion.periodo_id}'

    with transaction.atomic():
        try:
            gasto, creado = egresos_svc.registrar_gasto(
                empresa, usuario,
                categoria_id=cat.pk,
                descripcion=descripcion[:200],
                valor=liquidacion.neto_pagar,
                fecha=fecha,
                metodo_id=metodo_id,
                observaciones=observaciones or f'Pago liquidación #{liquidacion.pk}',
                referencia=referencia,
            )
        except ValueError as e:
            msg = str(e)
            if 'Saldo insuficiente' in msg or 'Efectivo insuficiente' in msg:
                msg = (
                    f'No se pudo pagar la nómina de {liquidacion.empleado.nombre_completo}. {msg}'
                )
            raise ValueError(msg) from e
        # Vincular campos de nómina al gasto (si existen)
        if hasattr(gasto, 'empleado_id'):
            gasto.empleado = liquidacion.empleado
            gasto.tipo_gasto_nomina = 'liquidacion'
            gasto.save(update_fields=['empleado', 'tipo_gasto_nomina'])

        liquidacion.gasto = gasto
        liquidacion.estado = EstadoLiquidacion.PAGADA
        liquidacion.fecha_pago = fecha
        liquidacion.metodo_pago_id = metodo_id
        liquidacion.pagado_por = usuario
        liquidacion.save()
        return liquidacion


def liquidar_periodo(empresa, usuario, periodo, empleado_ids=None):
    """Calcula liquidaciones de todos los empleados activos (o los indicados)."""
    qs = Empleado.objects.filter(empresa=empresa, estado=EstadoEmpleado.ACTIVO)
    if empleado_ids:
        qs = qs.filter(pk__in=empleado_ids)
    resultados = []
    errores = []
    for emp in qs:
        try:
            liq = calcular_liquidacion(empresa, usuario, periodo, emp)
            resultados.append(liq)
        except ValueError as e:
            errores.append({'empleado': emp, 'error': str(e)})
    return resultados, errores


# ---------------------------------------------------------------------------
# Novedades
# ---------------------------------------------------------------------------

def registrar_novedad(empresa, usuario, empleado, concepto_id, fecha, valor_total,
                      cantidad=1, valor_unitario=None, descripcion='', periodo=None):
    conc = ConceptoNomina.objects.filter(pk=concepto_id, empresa=empresa, activo=True).first()
    if conc is None:
        raise ValueError('Concepto de nómina no válido.')
    valor_total = _decimal(valor_total, 'el valor total')
    cantidad = _decimal(cantidad, default=Decimal('1'))
    if valor_unitario is None and cantidad:
        valor_unitario = _redondear(valor_total / cantidad) if cantidad else valor_total
    else:
        valor_unitario = _decimal(valor_unitario, default=valor_total)
    fecha = _parse_fecha(fecha) or date.today()
    return Novedad.objects.create(
        empresa=empresa,
        empleado=empleado,
        concepto=conc,
        periodo=periodo,
        fecha=fecha,
        cantidad=cantidad,
        valor_unitario=valor_unitario,
        valor_total=valor_total,
        descripcion=(descripcion or '').strip()[:255],
        registrado_por=usuario,
    )


# ---------------------------------------------------------------------------
# Reportes / consultas
# ---------------------------------------------------------------------------

def resumen_periodo(periodo):
    liqs = Liquidacion.objects.filter(periodo=periodo).exclude(estado=EstadoLiquidacion.ANULADA)
    agg = liqs.aggregate(
        total_dev=Sum('total_devengado'),
        total_ded=Sum('total_deducciones'),
        total_neto=Sum('neto_pagar'),
        total_ant=Sum('total_anticipos'),
    )
    return {
        'cantidad': liqs.count(),
        'pagadas': liqs.filter(estado=EstadoLiquidacion.PAGADA).count(),
        'calculadas': liqs.filter(estado=EstadoLiquidacion.CALCULADA).count(),
        'total_devengado': agg['total_dev'] or CERO,
        'total_deducciones': agg['total_ded'] or CERO,
        'total_neto': agg['total_neto'] or CERO,
        'total_anticipos': agg['total_ant'] or CERO,
    }


def resumen_dashboard(empresa) -> dict:
    """Indicadores del panel de nómina."""
    from django.db.models import Sum
    from .models import AnticipoNomina, EstadoAnticipo, EstadoEmpleado, Empleado

    activos = Empleado.objects.filter(empresa=empresa, estado=EstadoEmpleado.ACTIVO).count()
    ants = AnticipoNomina.objects.filter(
        empleado__empresa=empresa, estado=EstadoAnticipo.PENDIENTE,
    )
    total = ants.aggregate(s=Sum('valor'))['s'] or CERO
    return {
        'empleados_activos': activos,
        'anticipos_pendientes_cant': ants.count(),
        'anticipos_pendientes_total': total,
    }

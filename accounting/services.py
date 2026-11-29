"""Servicios del módulo de Contabilidad (plan de cuentas y configuración)."""

from __future__ import annotations

from calendar import monthrange
from datetime import date
from decimal import Decimal

from django.db import transaction
from django.db.models import Count, Q
from django.utils import timezone

from .models import (
    ClaseCuenta,
    ConfiguracionContable,
    CuentaContable,
    EstadoPeriodo,
    ImpuestoContable,
    NaturalezaCuenta,
    PeriodoContable,
    TipoCuenta,
    TipoImpuesto,
)

# ---------------------------------------------------------------------------
# PUC base colombiano (simplificado pero usable)
# codigo, nombre, naturaleza, tipo, acepta_movimiento, nivel
# ---------------------------------------------------------------------------

PUC_BASE = [
    # Clase 1 Activo
    ('1', 'ACTIVO', 'debito', 'balance', False, 1),
    ('11', 'DISPONIBLE', 'debito', 'balance', False, 2),
    ('1105', 'Caja', 'debito', 'balance', False, 3),
    ('110505', 'Caja general', 'debito', 'balance', True, 4),
    ('110510', 'Cajas menores', 'debito', 'balance', True, 4),
    ('1110', 'Bancos', 'debito', 'balance', False, 3),
    ('111005', 'Moneda nacional', 'debito', 'balance', True, 4),
    ('111010', 'Moneda extranjera', 'debito', 'balance', True, 4),
    ('13', 'DEUDORES', 'debito', 'balance', False, 2),
    ('1305', 'Clientes', 'debito', 'balance', False, 3),
    ('130505', 'Nacionales', 'debito', 'balance', True, 4),
    ('1330', 'Anticipos y avances', 'debito', 'balance', True, 3),
    ('1355', 'Anticipo de impuestos y contribuciones', 'debito', 'balance', False, 3),
    ('135515', 'IVA descontable', 'debito', 'balance', True, 4),
    ('135517', 'Retención en la fuente', 'debito', 'balance', True, 4),
    ('14', 'INVENTARIOS', 'debito', 'balance', False, 2),
    ('1435', 'Mercancías no fabricadas por la empresa', 'debito', 'balance', True, 3),
    ('15', 'PROPIEDADES, PLANTA Y EQUIPO', 'debito', 'balance', False, 2),
    ('1524', 'Equipo de oficina', 'debito', 'balance', True, 3),
    ('1528', 'Equipo de computación y comunicación', 'debito', 'balance', True, 3),
    # Clase 2 Pasivo
    ('2', 'PASIVO', 'credito', 'balance', False, 1),
    ('21', 'OBLIGACIONES FINANCIERAS', 'credito', 'balance', False, 2),
    ('2105', 'Bancos nacionales', 'credito', 'balance', True, 3),
    ('22', 'PROVEEDORES', 'credito', 'balance', False, 2),
    ('2205', 'Nacionales', 'credito', 'balance', True, 3),
    ('23', 'CUENTAS POR PAGAR', 'credito', 'balance', False, 2),
    ('2335', 'Costos y gastos por pagar', 'credito', 'balance', True, 3),
    ('2365', 'Retención en la fuente', 'credito', 'balance', True, 3),
    ('2367', 'IVA retenido', 'credito', 'balance', True, 3),
    ('2368', 'Impuesto de industria y comercio retenido', 'credito', 'balance', True, 3),
    ('24', 'IMPUESTOS, GRAVÁMENES Y TASAS', 'credito', 'balance', False, 2),
    ('2408', 'Impuesto sobre las ventas por pagar', 'credito', 'balance', True, 3),
    ('2412', 'Impuesto de industria y comercio', 'credito', 'balance', True, 3),
    ('25', 'OBLIGACIONES LABORALES', 'credito', 'balance', False, 2),
    ('2505', 'Salarios por pagar', 'credito', 'balance', True, 3),
    ('2510', 'Cesantías consolidadas', 'credito', 'balance', True, 3),
    # Clase 3 Patrimonio
    ('3', 'PATRIMONIO', 'credito', 'balance', False, 1),
    ('31', 'CAPITAL SOCIAL', 'credito', 'balance', False, 2),
    ('3105', 'Capital suscrito y pagado', 'credito', 'balance', True, 3),
    ('33', 'RESERVAS', 'credito', 'balance', False, 2),
    ('3305', 'Reservas obligatorias', 'credito', 'balance', True, 3),
    ('36', 'RESULTADOS DEL EJERCICIO', 'credito', 'balance', False, 2),
    ('3605', 'Utilidad del ejercicio', 'credito', 'balance', True, 3),
    ('3610', 'Pérdida del ejercicio', 'debito', 'balance', True, 3),
    # Clase 4 Ingresos
    ('4', 'INGRESOS', 'credito', 'resultado', False, 1),
    ('41', 'OPERACIONALES', 'credito', 'resultado', False, 2),
    ('4135', 'Comercio al por mayor y al por menor', 'credito', 'resultado', True, 3),
    ('4175', 'Devoluciones en ventas', 'debito', 'resultado', True, 3),
    ('42', 'NO OPERACIONALES', 'credito', 'resultado', False, 2),
    ('4210', 'Financieros', 'credito', 'resultado', True, 3),
    ('4295', 'Diversos', 'credito', 'resultado', True, 3),
    # Clase 5 Gastos
    ('5', 'GASTOS', 'debito', 'resultado', False, 1),
    ('51', 'OPERACIONALES DE ADMINISTRACIÓN', 'debito', 'resultado', False, 2),
    ('5105', 'Gastos de personal', 'debito', 'resultado', True, 3),
    ('5110', 'Honorarios', 'debito', 'resultado', True, 3),
    ('5120', 'Arrendamientos', 'debito', 'resultado', True, 3),
    ('5135', 'Servicios', 'debito', 'resultado', True, 3),
    ('5140', 'Gastos legales', 'debito', 'resultado', True, 3),
    ('5195', 'Diversos', 'debito', 'resultado', True, 3),
    ('52', 'OPERACIONALES DE VENTAS', 'debito', 'resultado', False, 2),
    ('5205', 'Gastos de personal', 'debito', 'resultado', True, 3),
    ('5235', 'Servicios', 'debito', 'resultado', True, 3),
    ('53', 'NO OPERACIONALES', 'debito', 'resultado', False, 2),
    ('5305', 'Financieros', 'debito', 'resultado', True, 3),
    ('5315', 'Gastos extraordinarios', 'debito', 'resultado', True, 3),
    # Clase 6 Costos de ventas
    ('6', 'COSTOS DE VENTAS', 'debito', 'resultado', False, 1),
    ('61', 'COSTO DE VENTAS Y DE PRESTACIÓN DE SERVICIOS', 'debito', 'resultado', False, 2),
    ('6135', 'Comercio al por mayor y al por menor', 'debito', 'resultado', True, 3),
]

IMPUESTOS_BASE = [
    ('iva', 'IVA19', 'IVA 19%', Decimal('19.000'), 0),
    ('iva', 'IVA5', 'IVA 5%', Decimal('5.000'), 1),
    ('iva', 'IVA0', 'IVA 0% / Exento', Decimal('0.000'), 2),
    ('retefuente', 'RF_COMPRAS', 'ReteFuente compras', Decimal('2.500'), 0),
    ('retefuente', 'RF_SERVICIOS', 'ReteFuente servicios', Decimal('4.000'), 1),
    ('retefuente', 'RF_HONORARIOS', 'ReteFuente honorarios', Decimal('11.000'), 2),
    ('reteiva', 'RETEIVA15', 'ReteIVA 15%', Decimal('15.000'), 0),
    ('reteica', 'RETEICA', 'ReteICA', Decimal('0.966'), 0),
]


def _naturaleza_por_clase(clase: str) -> str:
    if clase in ('1', '5', '6', '7', '8'):
        return NaturalezaCuenta.DEBITO
    return NaturalezaCuenta.CREDITO


def _tipo_por_clase(clase: str) -> str:
    if clase in ('4', '5', '6', '7'):
        return TipoCuenta.RESULTADO
    if clase in ('8', '9'):
        return TipoCuenta.ORDEN
    return TipoCuenta.BALANCE


# ---------------------------------------------------------------------------
# Plan de cuentas
# ---------------------------------------------------------------------------

def listar_cuentas(empresa, *, q='', clase='', solo_activas=True, solo_movimiento=False):
    qs = CuentaContable.objects.filter(empresa=empresa)
    if solo_activas:
        qs = qs.filter(activa=True)
    if clase:
        qs = qs.filter(clase=clase)
    if solo_movimiento:
        qs = qs.filter(acepta_movimiento=True)
    if q:
        qs = qs.filter(Q(codigo__icontains=q) | Q(nombre__icontains=q))
    return qs.select_related('padre').order_by('codigo')


def contar_cuentas_activas(empresa) -> int:
    return CuentaContable.objects.filter(empresa=empresa, activa=True).count()


@transaction.atomic
def sembrar_plan_cuentas(empresa, usuario=None) -> int:
    """Crea el PUC base si la empresa aún no tiene cuentas. Devuelve cuántas creó."""
    if CuentaContable.objects.filter(empresa=empresa).exists():
        return 0
    por_codigo = {}
    creadas = 0
    for codigo, nombre, nat, tipo, acepta, nivel in PUC_BASE:
        padre = None
        # Buscar el padre más específico ya creado
        for i in range(len(codigo) - 1, 0, -1):
            pref = codigo[:i]
            if pref in por_codigo:
                padre = por_codigo[pref]
                break
        c = CuentaContable.objects.create(
            empresa=empresa,
            codigo=codigo,
            nombre=nombre,
            clase=codigo[0],
            naturaleza=nat,
            tipo=tipo,
            padre=padre,
            nivel=nivel,
            acepta_movimiento=acepta,
            es_sistema=True,
            activa=True,
            orden=creadas,
            creado_por=usuario,
        )
        por_codigo[codigo] = c
        creadas += 1
    # Vincular cuentas por defecto en configuración
    cfg = obtener_o_crear_config(empresa, usuario)
    mapa = {
        'cuenta_caja': '110505',
        'cuenta_banco': '111005',
        'cuenta_clientes': '130505',
        'cuenta_proveedores': '2205',
        'cuenta_ingresos_ventas': '4135',
        'cuenta_costo_ventas': '6135',
        'cuenta_iva_generado': '2408',
        'cuenta_iva_descontable': '135515',
        'cuenta_retencion_fuente': '2365',
    }
    for campo, codigo in mapa.items():
        cuenta = por_codigo.get(codigo)
        if cuenta:
            setattr(cfg, campo, cuenta)
    cfg.save()
    return creadas


def crear_cuenta(empresa, usuario, datos) -> CuentaContable:
    codigo = (datos.get('codigo') or '').strip()
    nombre = (datos.get('nombre') or '').strip()
    if not codigo:
        raise ValueError('El código de la cuenta es obligatorio.')
    if not nombre:
        raise ValueError('El nombre de la cuenta es obligatorio.')
    if not codigo[0].isdigit() or codigo[0] not in dict(ClaseCuenta.choices):
        raise ValueError('El código debe iniciar con una clase válida (1-9).')
    if CuentaContable.objects.filter(empresa=empresa, codigo=codigo).exists():
        raise ValueError(f'Ya existe una cuenta con el código {codigo}.')

    padre = None
    padre_id = (datos.get('padre') or '').strip()
    if padre_id:
        padre = CuentaContable.objects.filter(pk=padre_id, empresa=empresa).first()
        if not padre:
            raise ValueError('Cuenta padre no encontrada.')
        if not padre.activa:
            raise ValueError('Activa la cuenta padre antes de crear una subcuenta.')
        if padre.acepta_movimiento:
            raise ValueError('La cuenta padre debe ser una cuenta de agrupación.')
        if not codigo.startswith(padre.codigo):
            raise ValueError(
                f'El código debe comenzar con el de la cuenta padre ({padre.codigo}).'
            )

    clase = codigo[0]
    naturaleza = datos.get('naturaleza') or _naturaleza_por_clase(clase)
    if naturaleza not in dict(NaturalezaCuenta.choices):
        naturaleza = _naturaleza_por_clase(clase)
    tipo = datos.get('tipo') or _tipo_por_clase(clase)
    if tipo not in dict(TipoCuenta.choices):
        tipo = _tipo_por_clase(clase)

    acepta = datos.get('acepta_movimiento')
    if isinstance(acepta, str):
        acepta = acepta.lower() in ('1', 'true', 'on', 'si', 'sí')
    elif acepta is None:
        acepta = bool(padre)  # por defecto, hijas de algo aceptan movimiento

    cuenta = CuentaContable(
        empresa=empresa,
        codigo=codigo,
        nombre=nombre,
        descripcion=(datos.get('descripcion') or '').strip(),
        clase=clase,
        naturaleza=naturaleza,
        tipo=tipo,
        padre=padre,
        acepta_movimiento=bool(acepta),
        activa=True,
        creado_por=usuario,
    )
    cuenta.full_clean()
    cuenta.save()
    return cuenta


def actualizar_cuenta(cuenta, datos) -> CuentaContable:
    if 'nombre' in datos:
        nombre = (datos.get('nombre') or '').strip()
        if not nombre:
            raise ValueError('El nombre no puede quedar vacío.')
        cuenta.nombre = nombre
    if 'descripcion' in datos:
        cuenta.descripcion = (datos.get('descripcion') or '').strip()
    con_movimientos = cuenta.lineas_asiento.exists()
    if 'naturaleza' in datos and datos['naturaleza'] in dict(NaturalezaCuenta.choices):
        if con_movimientos and datos['naturaleza'] != cuenta.naturaleza:
            raise ValueError('Una cuenta con movimientos conserva su naturaleza histórica.')
        cuenta.naturaleza = datos['naturaleza']
    if 'tipo' in datos and datos['tipo'] in dict(TipoCuenta.choices):
        cuenta.tipo = datos['tipo']
    if 'acepta_movimiento' in datos:
        v = datos['acepta_movimiento']
        if isinstance(v, str):
            v = v.lower() in ('1', 'true', 'on', 'si', 'sí')
        if v and cuenta.hijos.exists():
            raise ValueError('Una cuenta con subcuentas no puede aceptar movimientos.')
        cuenta.acepta_movimiento = bool(v)
    if 'activa' in datos:
        v = datos['activa']
        if isinstance(v, str):
            v = v.lower() in ('1', 'true', 'on', 'si', 'sí')
        if not v and cuenta.activa:
            _validar_desactivacion(cuenta)
        if v and cuenta.padre_id and not cuenta.padre.activa:
            raise ValueError('Activa primero la cuenta padre.')
        cuenta.activa = bool(v)
    # Código solo editable si no es de sistema y no tiene hijos
    nuevo_codigo = (datos.get('codigo') or '').strip()
    if nuevo_codigo and nuevo_codigo != cuenta.codigo:
        if con_movimientos and nuevo_codigo[0] != cuenta.clase:
            raise ValueError('Una cuenta con movimientos no puede cambiar de clase.')
        if cuenta.es_sistema:
            raise ValueError('No se puede cambiar el código de una cuenta de sistema.')
        if cuenta.hijos.exists():
            raise ValueError('No se puede cambiar el código de una cuenta con subcuentas.')
        if CuentaContable.objects.filter(
            empresa=cuenta.empresa, codigo=nuevo_codigo,
        ).exclude(pk=cuenta.pk).exists():
            raise ValueError(f'Ya existe una cuenta con el código {nuevo_codigo}.')
        cuenta.codigo = nuevo_codigo
        cuenta.clase = nuevo_codigo[0]
    cuenta.full_clean()
    cuenta.save()
    return cuenta


def _validar_desactivacion(cuenta):
    if cuenta.hijos.filter(activa=True).exists():
        raise ValueError('Desactiva primero las subcuentas activas.')
    if cuenta.es_sistema and cuenta.nivel <= 2:
        raise ValueError('No se pueden desactivar las clases o grupos del PUC base.')
def desactivar_cuenta(cuenta) -> CuentaContable:
    _validar_desactivacion(cuenta)
    cuenta.activa = False
    cuenta.save(update_fields=['activa', 'fecha_actualizacion'])
    return cuenta


def eliminar_cuenta(cuenta):
    if cuenta.es_sistema:
        raise ValueError('Las cuentas de sistema no se eliminan; desactívalas si no las usas.')
    if cuenta.hijos.exists():
        raise ValueError('La cuenta tiene subcuentas; elimínalas o reasígnalas antes.')
    from django.db.models.deletion import ProtectedError

    try:
        cuenta.delete()
    except ProtectedError as exc:
        raise ValueError('La cuenta tiene referencias contables. Puedes desactivarla para conservar su historial.') from exc


# ---------------------------------------------------------------------------
# Configuración y períodos
# ---------------------------------------------------------------------------

def obtener_o_crear_config(empresa, usuario=None) -> ConfiguracionContable:
    cfg, _ = ConfiguracionContable.objects.get_or_create(
        empresa=empresa,
        defaults={'actualizado_por': usuario},
    )
    return cfg


@transaction.atomic
def actualizar_config(empresa, usuario, datos) -> ConfiguracionContable:
    from .models import AsientoContable

    type(empresa).objects.select_for_update().get(pk=empresa.pk)
    cfg = ConfiguracionContable.objects.select_for_update().get(pk=obtener_o_crear_config(empresa, usuario).pk)
    for campo in (
        'moneda', 'decimales', 'anio_fiscal_inicio', 'prefijo_asiento',
        'siguiente_numero_asiento', 'notas',
    ):
        if campo in datos and datos[campo] is not None:
            val = datos[campo]
            if campo in ('decimales', 'anio_fiscal_inicio', 'siguiente_numero_asiento'):
                try:
                    val = int(val)
                except (TypeError, ValueError) as exc:
                    raise ValueError('Revisa los valores numéricos de la configuración.') from exc
            if campo == 'siguiente_numero_asiento':
                anterior = AsientoContable.objects.filter(empresa=empresa).order_by('-numero').values_list('numero', flat=True).first()
                if val <= (anterior or 0):
                    raise ValueError('El siguiente número de asiento debe ser mayor que el último utilizado.')
            setattr(cfg, campo, val)
    for flag in (
        'exigir_periodo_abierto', 'permitir_asientos_futuros',
        'numeracion_asientos_automatica',
    ):
        if flag in datos:
            v = datos[flag]
            if isinstance(v, str):
                v = v.lower() in ('1', 'true', 'on', 'si', 'sí')
            setattr(cfg, flag, bool(v))
        elif f'{flag}_present' in datos:
            # checkbox no enviado = False
            setattr(cfg, flag, False)

    for campo in (
        'cuenta_caja', 'cuenta_banco', 'cuenta_clientes', 'cuenta_proveedores',
        'cuenta_ingresos_ventas', 'cuenta_costo_ventas', 'cuenta_iva_generado',
        'cuenta_iva_descontable', 'cuenta_retencion_fuente',
        'cuenta_inventario_compras', 'cuenta_servicios_compras', 'cuenta_activos_compras',
    ):
        if campo in datos:
            raw = datos[campo]
            if not raw:
                setattr(cfg, f'{campo}_id', None)
            else:
                c = CuentaContable.objects.filter(
                    pk=raw, empresa=empresa, activa=True, acepta_movimiento=True,
                ).first()
                if not c:
                    raise ValueError('Selecciona una cuenta auxiliar activa perteneciente a esta empresa.')
                setattr(cfg, campo, c)
    cfg.actualizado_por = usuario
    cfg.save()
    return cfg


def listar_periodos(empresa):
    return PeriodoContable.objects.filter(empresa=empresa).order_by('-anio', '-mes')


def periodo_vigente(empresa):
    hoy = date.today()
    return (
        PeriodoContable.objects.filter(
            empresa=empresa, anio=hoy.year, mes=hoy.month,
        ).first()
        or PeriodoContable.objects.filter(
            empresa=empresa, estado=EstadoPeriodo.ABIERTO,
        ).order_by('-anio', '-mes').first()
    )


def crear_periodo(empresa, anio, mes) -> PeriodoContable:
    anio, mes = int(anio), int(mes)
    if not (1 <= mes <= 12):
        raise ValueError('Mes inválido (1-12).')
    if PeriodoContable.objects.filter(empresa=empresa, anio=anio, mes=mes).exists():
        raise ValueError(f'Ya existe el período {anio}-{mes:02d}.')
    ultimo = monthrange(anio, mes)[1]
    return PeriodoContable.objects.create(
        empresa=empresa,
        anio=anio,
        mes=mes,
        fecha_inicio=date(anio, mes, 1),
        fecha_fin=date(anio, mes, ultimo),
        estado=EstadoPeriodo.ABIERTO,
    )


def asegurar_periodo_actual(empresa) -> PeriodoContable:
    hoy = date.today()
    p = PeriodoContable.objects.filter(empresa=empresa, anio=hoy.year, mes=hoy.month).first()
    if p:
        return p
    return crear_periodo(empresa, hoy.year, hoy.month)


@transaction.atomic
def cerrar_periodo(periodo, usuario) -> PeriodoContable:
    type(periodo.empresa).objects.select_for_update().get(pk=periodo.empresa_id)
    periodo = PeriodoContable.objects.select_for_update().get(pk=periodo.pk)
    if periodo.estado != EstadoPeriodo.ABIERTO:
        raise ValueError('Solo se pueden cerrar períodos abiertos.')
    periodo.estado = EstadoPeriodo.CERRADO
    periodo.cerrado_por = usuario
    periodo.fecha_cierre = timezone.now()
    periodo.save()
    return periodo


@transaction.atomic
def reabrir_periodo(periodo, usuario) -> PeriodoContable:
    type(periodo.empresa).objects.select_for_update().get(pk=periodo.empresa_id)
    periodo = PeriodoContable.objects.select_for_update().get(pk=periodo.pk)
    if periodo.estado != EstadoPeriodo.CERRADO:
        raise ValueError('Solo se pueden reabrir períodos cerrados.')
    # No reabrir si hay un período posterior abierto? Permitimos con advertencia en UI.
    periodo.estado = EstadoPeriodo.ABIERTO
    periodo.cerrado_por = None
    periodo.fecha_cierre = None
    periodo.save()
    return periodo


# ---------------------------------------------------------------------------
# Impuestos
# ---------------------------------------------------------------------------

def sembrar_impuestos(empresa) -> int:
    if ImpuestoContable.objects.filter(empresa=empresa).exists():
        return 0
    n = 0
    for tipo, codigo, nombre, tarifa, orden in IMPUESTOS_BASE:
        ImpuestoContable.objects.create(
            empresa=empresa,
            tipo=tipo,
            codigo=codigo,
            nombre=nombre,
            tarifa=tarifa,
            orden=orden,
            activo=True,
            es_sistema=True,
        )
        n += 1
    return n


def listar_impuestos(empresa, *, solo_activos=True):
    qs = ImpuestoContable.objects.filter(empresa=empresa).select_related('cuenta_contable')
    if solo_activos:
        qs = qs.filter(activo=True)
    return qs.order_by('tipo', 'orden', 'nombre')


def crear_impuesto(empresa, datos) -> ImpuestoContable:
    codigo = (datos.get('codigo') or '').strip().upper()
    nombre = (datos.get('nombre') or '').strip()
    tipo = datos.get('tipo') or TipoImpuesto.OTRO
    if not codigo or not nombre:
        raise ValueError('Código y nombre son obligatorios.')
    if tipo not in dict(TipoImpuesto.choices):
        raise ValueError('Tipo de impuesto no válido.')
    if ImpuestoContable.objects.filter(empresa=empresa, codigo=codigo).exists():
        raise ValueError(f'Ya existe un impuesto con código {codigo}.')
    try:
        tarifa = Decimal(str(datos.get('tarifa') or '0').replace(',', '.'))
    except Exception as e:
        raise ValueError('Tarifa inválida.') from e
    cuenta = None
    if datos.get('cuenta_contable'):
        cuenta = CuentaContable.objects.filter(
            pk=datos['cuenta_contable'], empresa=empresa,
        ).first()
    return ImpuestoContable.objects.create(
        empresa=empresa,
        tipo=tipo,
        codigo=codigo,
        nombre=nombre,
        tarifa=tarifa,
        cuenta_contable=cuenta,
        base_minima=Decimal(str(datos.get('base_minima') or '0').replace(',', '.') or '0'),
        activo=True,
    )


def actualizar_impuesto(impuesto, datos) -> ImpuestoContable:
    if 'nombre' in datos:
        impuesto.nombre = (datos['nombre'] or '').strip() or impuesto.nombre
    if 'tarifa' in datos:
        try:
            impuesto.tarifa = Decimal(str(datos['tarifa']).replace(',', '.'))
        except Exception as e:
            raise ValueError('Tarifa inválida.') from e
    if 'activo' in datos:
        v = datos['activo']
        if isinstance(v, str):
            v = v.lower() in ('1', 'true', 'on', 'si', 'sí')
        impuesto.activo = bool(v)
    if 'cuenta_contable' in datos:
        raw = datos['cuenta_contable']
        if not raw:
            impuesto.cuenta_contable = None
        else:
            impuesto.cuenta_contable = CuentaContable.objects.filter(
                pk=raw, empresa=impuesto.empresa,
            ).first()
    impuesto.save()
    return impuesto


def resumen_dashboard(empresa) -> dict:
    """Datos reales para las tarjetas del catálogo en el dashboard."""
    activas = contar_cuentas_activas(empresa)
    periodo = periodo_vigente(empresa)
    return {
        'cuentas_activas': activas,
        'periodo_etiqueta': periodo.etiqueta if periodo else 'Sin período',
        'periodo': periodo,
    }

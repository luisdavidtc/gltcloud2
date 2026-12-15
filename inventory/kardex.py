"""Kardex de inventario: cálculo cronológico con costo promedio ponderado.

El Kardex NO guarda nada propio: se *deriva* del historial inmutable
`MovimientoInventario` (una fila por cada cambio de stock, escrita por compras,
ventas, anulaciones, traslados, ajustes, conteos, tienda…). Por eso:

* nunca altera registros históricos;
* no puede duplicar movimientos (la unicidad por `clave` ya vive en el historial);
* los saldos salen de lo que realmente quedó registrado y se comparan contra el
  inventario real (`ProductoEmpresa`, `ExistenciaBodega`) para detectar descuadres.

Costo promedio (mismas reglas que el sistema):
* Entradas con costo (compra, traslado recibido, ajuste "entrada"): recalculan el
  promedio ponderado  (stock*prom + cant*costo) / (stock+cant), a 2 decimales.
* El resto de entradas (devoluciones, reintegros, conteo…) y todas las salidas
  se valoran al promedio vigente y no lo modifican.
* Saldo valorizado = unidades * costo promedio posterior.
* Si el movimiento trae `costo_promedio_posterior` (histórico exacto guardado al
  registrarlo) se usa tal cual; en movimientos anteriores se reconstruye.
"""

from dataclasses import dataclass, field
from datetime import datetime, time
from decimal import Decimal

from django.db import transaction
from django.db.models import Count, OuterRef, Subquery
from django.utils import timezone

from .models import ExistenciaBodega, MovimientoInventario, ProductoEmpresa

CERO = Decimal('0')
CENTAVO = Decimal('0.01')

TIPOS = [
    ('compra', 'Compra'),
    ('venta', 'Venta'),
    ('devolucion', 'Devolución'),
    ('ajuste', 'Ajuste'),
    ('traslado', 'Traslado'),
    ('baja', 'Baja'),
    ('consumo_receta', 'Consumo por receta'),
    ('reversa_receta', 'Reversa de consumo'),
    ('saldo_inicial', 'Saldo inicial'),
]
TIPOS_DICT = dict(TIPOS)

_O = MovimientoInventario.Origen
_MOTIVOS_DEVOLUCION = ('devolucion_cliente', 'devolucion_proveedor')
_MOTIVOS_BAJA = ('dano', 'vencimiento', 'perdida', 'uso_interno', 'muestra')


def clasificar(mov):
    """Tipo de Kardex (compra, venta, devolución, ajuste, traslado, baja…)."""
    o = mov.origen
    if o in (_O.CONSUMO_RECETA, _O.REVERSA_RECETA):
        return o
    if o == _O.COMPRA:
        return 'compra'
    if o in (_O.VENTA, _O.TIENDA):
        return 'venta'
    if o in (_O.ANULACION_VENTA, _O.TIENDA_DEVOLUCION, _O.NOTA_CREDITO):
        return 'devolucion'
    if o in (_O.TRASLADO_SALIDA, _O.TRASLADO_ENTRADA, _O.TRASLADO_REINTEGRO, _O.TRASLADO_BODEGA):
        return 'traslado'
    if o == _O.SALDO_INICIAL:
        return 'saldo_inicial'
    if o == _O.AJUSTE and mov.ajuste_id:
        motivo = mov.ajuste.motivo
        if motivo in _MOTIVOS_DEVOLUCION:
            return 'devolucion'
        if motivo in _MOTIVOS_BAJA:
            return 'baja'
    return 'ajuste'      # ajustes, conteos físicos, ediciones/importaciones de producto


def _entrada_ponderada(mov):
    """¿La entrada recalcula el costo promedio (entra con costo propio)?"""
    if mov.cantidad <= 0:
        return False
    if mov.origen in (_O.COMPRA, _O.TRASLADO_ENTRADA, _O.SALDO_INICIAL):
        return True
    return bool(mov.origen == _O.AJUSTE and mov.ajuste_id and mov.ajuste.tipo == 'entrada')


@dataclass
class Fila:
    mov: MovimientoInventario
    fecha: datetime
    documento: str
    tipo: str
    tipo_label: str
    detalle: str
    bodega: str
    usuario: str
    entrada: int
    salida: int
    costo_unitario: Decimal
    valor_entrada: Decimal
    valor_salida: Decimal
    costo_promedio: Decimal
    saldo_unidades: int
    saldo_valor: Decimal
    costo_promedio_antes: Decimal = CERO
    saldo_anterior: int = 0
    salto: int = 0              # unidades que cambiaron SIN movimiento registrado antes de esta fila
    estimado: bool = False      # costo de apertura reconstruido (movimiento anterior al histórico exacto)


@dataclass
class Resultado:
    filas: list = field(default_factory=list)
    apertura_unidades: int = 0
    apertura_costo: Decimal = CERO
    apertura_valor: Decimal = CERO
    cierre_unidades: int = 0
    cierre_costo: Decimal = CERO
    cierre_valor: Decimal = CERO
    total_entradas: int = 0
    total_salidas: int = 0
    valor_entradas: Decimal = CERO
    valor_salidas: Decimal = CERO
    saltos: int = 0


def _q(valor):
    return Decimal(valor).quantize(CENTAVO)


def _cadena(movs):
    """Recorre TODO el historial del producto (empresa completa) en orden y
    calcula costo promedio y saldos. Devuelve una `Fila` por movimiento."""
    filas, avg, previo = [], None, None
    for m in movs:
        q, antes, despues = m.cantidad, m.stock_anterior, m.stock_posterior
        costo = m.costo_unitario or CERO
        ponderada = _entrada_ponderada(m)
        snap = m.costo_promedio_posterior
        estimado = False
        salto = 0 if previo is None or previo == antes else antes - previo
        if avg is None:
            if ponderada and snap is not None and antes > 0:
                # promedio previo despejado del posterior guardado
                avg = (snap * despues - Decimal(q) * costo) / antes
                if avg < 0:
                    avg = costo
            else:
                avg = costo
                estimado = ponderada and antes > 0 and snap is None
        antes_avg = avg
        if m.origen == _O.TRASLADO_BODEGA:
            despues_avg = snap if snap is not None else antes_avg
        elif snap is not None:
            despues_avg = snap
        elif ponderada:
            despues_avg = _q((Decimal(antes) * antes_avg + Decimal(q) * costo) / despues) if despues > 0 else costo
        else:
            despues_avg = antes_avg
        valor_mov = Decimal(abs(q)) * (costo if ponderada else antes_avg)
        filas.append(Fila(
            mov=m, fecha=m.fecha, documento=m.documento or m.detalle[:40], tipo=clasificar(m),
            tipo_label=TIPOS_DICT[clasificar(m)], detalle=m.detalle,
            bodega=m.bodega.nombre if m.bodega_id else '', usuario=str(m.usuario) if m.usuario_id else '',
            entrada=q if q > 0 else 0, salida=-q if q < 0 else 0,
            costo_unitario=_q(costo),
            valor_entrada=_q(valor_mov) if q > 0 else CERO, valor_salida=_q(valor_mov) if q < 0 else CERO,
            costo_promedio=despues_avg, saldo_unidades=despues, saldo_valor=_q(Decimal(despues) * despues_avg),
            costo_promedio_antes=antes_avg, saldo_anterior=antes, salto=salto, estimado=estimado,
        ))
        avg, previo = despues_avg, despues
    return filas


def _a_bodega(filas, bodega):
    """Vista de UNA bodega: saldo en unidades de la bodega, valorizado al
    costo promedio de la empresa en ese momento."""
    salida, previo = [], None
    for f in filas:
        m = f.mov
        if m.bodega_id != bodega.pk or m.bodega_stock_posterior is None:
            continue
        antes, despues = m.bodega_stock_anterior or 0, m.bodega_stock_posterior
        salto = 0 if previo is None or previo == antes else antes - previo
        salida.append(Fila(**{**f.__dict__, 'saldo_unidades': despues, 'saldo_anterior': antes,
                              'saldo_valor': _q(Decimal(despues) * f.costo_promedio), 'salto': salto}))
        previo = despues
    return salida


def _limites(desde, hasta):
    tz = timezone.get_current_timezone()
    d = timezone.make_aware(datetime.combine(desde, time.min), tz) if desde else None
    h = timezone.make_aware(datetime.combine(hasta, time.max), tz) if hasta else None
    return d, h


def historial(empresa, producto, bodega=None):
    movs = (MovimientoInventario.objects.filter(empresa=empresa, producto=producto)
            .select_related('ajuste', 'bodega', 'usuario').order_by('fecha', 'id'))
    filas = _cadena(list(movs))
    return _a_bodega(filas, bodega) if bodega else filas


def construir(empresa, producto, *, desde=None, hasta=None, bodega=None, tipo=None):
    """Kardex de un producto. Los saldos corren sobre TODO el historial, así que
    el saldo de apertura de un período es el real aunque se filtre por fecha."""
    todas = historial(empresa, producto, bodega)
    d, h = _limites(desde, hasta)
    previas = [f for f in todas if d and f.fecha < d]
    periodo = [f for f in todas if (not d or f.fecha >= d) and (not h or f.fecha <= h)]
    r = Resultado()
    if previas:
        u = previas[-1]
        r.apertura_unidades, r.apertura_costo, r.apertura_valor = u.saldo_unidades, u.costo_promedio, u.saldo_valor
    elif periodo:
        p = periodo[0]
        r.apertura_unidades, r.apertura_costo = p.saldo_anterior, p.costo_promedio_antes
        r.apertura_valor = _q(Decimal(p.saldo_anterior) * p.costo_promedio_antes)
    if periodo:
        u = periodo[-1]
        r.cierre_unidades, r.cierre_costo, r.cierre_valor = u.saldo_unidades, u.costo_promedio, u.saldo_valor
    else:
        r.cierre_unidades, r.cierre_costo, r.cierre_valor = r.apertura_unidades, r.apertura_costo, r.apertura_valor
    r.filas = [f for f in periodo if not tipo or f.tipo == tipo]
    r.total_entradas = sum(f.entrada for f in r.filas)
    r.total_salidas = sum(f.salida for f in r.filas)
    r.valor_entradas = sum((f.valor_entrada for f in r.filas), CERO)
    r.valor_salidas = sum((f.valor_salida for f in r.filas), CERO)
    r.saltos = sum(1 for f in r.filas if f.salto)
    return r


# ---------------------------------------------------------------------------
# Conciliación contra el inventario real
# ---------------------------------------------------------------------------

def conciliacion(empresa, producto, pe=None):
    """Compara el cierre del Kardex con el inventario real del producto."""
    pe = pe or ProductoEmpresa.objects.filter(empresa=empresa, producto=producto).first()
    filas = historial(empresa, producto)
    real_u = pe.stock if pe else 0
    real_c = (pe.costo_promedio or CERO) if pe else CERO
    real_v = _q(Decimal(real_u) * real_c)
    if filas:
        k_u, k_c, k_v = filas[-1].saldo_unidades, filas[-1].costo_promedio, filas[-1].saldo_valor
    else:
        k_u, k_c, k_v = 0, CERO, CERO
    dif_u, dif_v = real_u - k_u, real_v - k_v
    if not filas:
        estado = 'sin_historial' if real_u > 0 else 'sin_movimientos'
    elif dif_u == 0 and abs(dif_v) <= Decimal('0.50'):
        estado = 'ok'
    else:
        estado = 'descuadre'
    bodegas = []
    for ex in ExistenciaBodega.objects.filter(empresa=empresa, producto=producto).select_related('bodega'):
        fb = historial(empresa, producto, ex.bodega)
        if fb and fb[-1].saldo_unidades != ex.stock:
            bodegas.append({'bodega': ex.bodega, 'kardex': fb[-1].saldo_unidades, 'real': ex.stock})
    return {
        'estado': estado, 'unidades_kardex': k_u, 'unidades_real': real_u, 'dif_unidades': dif_u,
        'valor_kardex': k_v, 'valor_real': real_v, 'dif_valor': dif_v,
        'costo_kardex': k_c, 'costo_real': real_c,
        'saltos': sum(1 for f in filas if f.salto), 'bodegas_descuadradas': bodegas,
        'cuadrado': estado in ('ok', 'sin_movimientos') and not bodegas,
    }


def resumen_existencias(empresa):
    """Existencias reales (ProductoEmpresa) con el último saldo del historial y
    el nº de movimientos, para listar el estado de conciliación sin recorrer
    cada historial. Ojo: los movimientos se cuentan SOLO de esta empresa."""
    movs = MovimientoInventario.objects.filter(empresa=empresa, producto=OuterRef('producto'))
    ultimo = movs.order_by('-fecha', '-id').values('stock_posterior')[:1]
    cuenta = movs.order_by().values('producto').annotate(c=Count('id')).values('c')[:1]
    return (ProductoEmpresa.objects.filter(empresa=empresa).select_related('producto')
            .annotate(ultimo_post=Subquery(ultimo), n_mov=Subquery(cuenta)))


def estado_resumen(pe):
    """Estado rápido (solo unidades) de un `ProductoEmpresa` de `resumen_existencias`."""
    if not pe.n_mov:
        return 'sin_historial' if pe.stock > 0 else 'sin_movimientos'
    return 'ok' if pe.ultimo_post == pe.stock else 'descuadre'


@transaction.atomic
def conciliar_producto(empresa, producto, usuario=None):
    """Hace que el historial refleje la realidad INSERTANDO un movimiento
    "saldo inicial / conciliación" (nunca modifica ni borra los existentes y no
    cambia el stock ni las bodegas). Devuelve el movimiento creado o None."""
    pe = (ProductoEmpresa.objects.select_for_update().select_related('producto', 'empresa')
          .filter(empresa=empresa, producto=producto).first())
    if pe is None:
        return None
    filas = historial(empresa, producto)
    costo = _q(pe.costo_promedio or CERO)
    if filas:
        final_u, final_c = filas[-1].saldo_unidades, filas[-1].costo_promedio
    else:
        final_u, final_c = 0, CERO
    delta = pe.stock - final_u
    if delta == 0 and (not filas or abs(final_c - costo) < CENTAVO):
        return None
    if not filas and pe.stock == 0:
        return None
    n = MovimientoInventario.objects.filter(empresa=empresa, producto=producto,
                                            origen=MovimientoInventario.Origen.SALDO_INICIAL).count() + 1
    if not filas:
        detalle = 'Saldo inicial del Kardex: existencias previas al historial de movimientos'
    elif delta:
        detalle = f'Conciliación: el historial no registraba {Decimal(delta).normalize():+f} {producto.unidad_medida} frente al inventario real'
    else:
        detalle = 'Conciliación de costo: el costo promedio del Kardex se igualó al inventario real'
    return MovimientoInventario.objects.create(
        empresa=empresa, producto=producto, origen=MovimientoInventario.Origen.SALDO_INICIAL,
        cantidad=delta, stock_anterior=final_u, stock_posterior=pe.stock, costo_unitario=costo,
        costo_promedio_posterior=costo, documento='KARDEX-CONC', detalle=detalle, usuario=usuario,
        clave=f'kardex-conc:{pe.pk}:{n}',
    )


def conciliar_empresa(empresa, usuario=None, aplicar=False):
    """Revisa todos los productos de la empresa. Con `aplicar=False` solo lista
    lo que se haría (simulación). Devuelve [(producto, conciliacion_dict)]."""
    pendientes = []
    for pe in ProductoEmpresa.objects.filter(empresa=empresa).select_related('producto', 'empresa'):
        c = conciliacion(empresa, pe.producto, pe)
        if c['estado'] in ('descuadre', 'sin_historial'):
            pendientes.append((pe.producto, c))
            if aplicar:
                conciliar_producto(empresa, pe.producto, usuario)
    return pendientes

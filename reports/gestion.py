"""Consultas del panel de gestión. Los documentos se reconocen en su fecha de registro."""

from calendar import monthrange
from collections import defaultdict
from decimal import Decimal

from django import forms
from django.db.models import F, Q
from django.db.models.functions import Coalesce
from django.urls import reverse
from django.utils import timezone

from accounts.models import CustomUser
from cashregister.models import CashMovement, CashSession
from company.models import PaymentMethod
from creditos.models import AbonoCredito
from creditos.services import FORMAS_FINANCIADAS
from ingresos_egresos.models import Estado, Gasto
from inventory.models import ProductoEmpresa
from purchases.models import Compra
from sales.models import NotaVenta, Sale, SalePayment
from security.privilegios import permisos_del_rol

CERO = Decimal('0')
CENTAVO = Decimal('0.01')
NO_COBRO = {*FORMAS_FINANCIADAS, 'saldo-favor', 'saldo_favor', 'plan-separe'}

SECCIONES = {
    'ventas': ('Ventas y notas', ('Fecha', 'Sucursal', 'Documento', 'Vendedor', 'Importe', 'Descuentos', 'IVA')),
    'cobros': ('Cobros por método', ('Fecha', 'Sucursal', 'Documento', 'Método', 'Movimiento', 'Importe')),
    'iva': ('IVA del período', ('Fecha', 'Sucursal', 'Documento', 'Tipo', 'Base gravada', 'IVA generado', 'IVA compras')),
    'ganancias': ('Ganancias y gastos', ('Fecha', 'Sucursal', 'Documento', 'Ingreso sin IVA', 'Costo de venta', 'Gasto', 'Resultado')),
    'caja': ('Movimientos de caja', ('Fecha', 'Sucursal', 'Caja', 'Concepto', 'Ingresos', 'Egresos')),
    'cierres': ('Cierres de caja', ('Fecha', 'Sucursal', 'Caja', 'Usuario', 'Esperado', 'Contado', 'Diferencia')),
    'compras': ('Compras confirmadas', ('Fecha', 'Sucursal', 'Documento', 'Proveedor', 'IVA', 'Total')),
    'productos': ('Productos más vendidos', ('Código', 'Producto', 'Unidades netas', 'Venta neta')),
    'inventario': ('Existencias actuales', ('Sucursal', 'Código', 'Producto', 'Stock', 'Mínimo', 'Estado')),
}


def sucursales_autorizadas(request):
    activas = request.user.empresas_accesibles.filter(
        modulos_activos__modulo__codigo='reportes', modulos_activos__activo=True,
    ).distinct()
    autorizadas = []
    for empresa in activas:
        rol = request.user.rol_en(empresa)
        if request.user.is_superuser or (request.user.es_dueno and rol == 'admin') or (
            'reportes.ver' in permisos_del_rol(empresa, rol)
        ):
            autorizadas.append(empresa)
    return autorizadas


class FiltrosGestion(forms.Form):
    periodo = forms.ChoiceField(choices=(('dia', 'Día'), ('mes', 'Mes'), ('rango', 'Personalizado')))
    desde = forms.DateField(label='Desde', widget=forms.DateInput(attrs={'type': 'date'}, format='%Y-%m-%d'))
    hasta = forms.DateField(label='Hasta', required=False,
                            widget=forms.DateInput(attrs={'type': 'date'}, format='%Y-%m-%d'))
    empresa = forms.ChoiceField(label='Sucursal', required=False)
    usuario = forms.ModelChoiceField(label='Vendedor', queryset=CustomUser.objects.none(),
                                     empty_label='Todos', required=False)
    metodo_pago = forms.ModelChoiceField(label='Método de pago', queryset=PaymentMethod.objects.none(),
                                        empty_label='Todos', required=False)

    def __init__(self, request, sucursales):
        hoy = timezone.localdate()
        datos = request.GET.copy()
        datos.setdefault('periodo', 'mes')
        datos.setdefault('desde', hoy.replace(day=1).isoformat())
        datos.setdefault('empresa', str(request.empresa.pk))
        super().__init__(datos)
        self.fields['empresa'].choices = [('todas', 'Todas las autorizadas')] + [
            (str(empresa.pk), empresa.nombre_comercial) for empresa in sucursales
        ]
        vendedores = Sale.objects.filter(empresa__in=sucursales).order_by().values('vendedor_id')
        self.fields['usuario'].queryset = CustomUser.objects.filter(
            Q(empresa__in=sucursales, role__in=('admin', 'vendedor', 'cajero')) | Q(pk__in=vendedores)
        ).order_by('first_name', 'username')
        self.fields['metodo_pago'].queryset = PaymentMethod.objects.filter(
            company__empresa__in=sucursales,
        ).select_related('company').order_by('nombre', 'company__empresa_id')
        self.fields['metodo_pago'].label_from_instance = lambda metodo: f'{metodo.nombre} · {metodo.company.nombre_comercial}'
        for nombre, campo in self.fields.items():
            campo.widget.attrs['class'] = 'form-control' if nombre in ('desde', 'hasta') else 'form-select'

    def clean(self):
        datos = super().clean()
        desde, hasta, periodo = datos.get('desde'), datos.get('hasta'), datos.get('periodo')
        if desde and periodo == 'mes':
            datos['desde'] = desde.replace(day=1)
            datos['hasta'] = desde.replace(day=monthrange(desde.year, desde.month)[1])
        elif desde and periodo == 'dia':
            datos['hasta'] = desde
        elif periodo == 'rango':
            if not hasta:
                self.add_error('hasta', 'Indica la fecha final.')
            elif desde and hasta < desde:
                self.add_error('hasta', 'La fecha final debe ser igual o posterior al inicio.')
        return datos


def _dia(fecha):
    return timezone.localdate(fecha)


def _persona(usuario):
    return (usuario.get_full_name() or usuario.username) if usuario else '—'


def _documento(venta):
    return f'Factura {venta.numero_factura}' if venta.numero_factura else venta.numero


def _fila(filas, seccion, valores, ruta=None, pk=None):
    if seccion in filas:
        filas[seccion].append({'valores': valores, 'url': reverse(ruta, args=[pk]) if ruta else ''})


def _impuesto_incluido(importe, tarifa):
    return (importe - importe / (1 + tarifa / 100)).quantize(CENTAVO)


def consultar(empresas, filtros, seccion):
    desde, hasta = filtros['desde'], filtros['hasta']
    vendedor, metodo = filtros.get('usuario'), filtros.get('metodo_pago')
    periodo = (desde, hasta)
    filas = {seccion: []}
    kpi = defaultdict(lambda: CERO)
    series = defaultdict(lambda: defaultdict(lambda: CERO))
    metodos = defaultdict(lambda: CERO)
    productos = defaultdict(lambda: [CERO, CERO])
    agrupacion_mensual = (hasta - desde).days > 92

    def serie(fecha, clave, valor):
        series[fecha.replace(day=1) if agrupacion_mensual else fecha][clave] += valor

    def cobro(dia, sucursal, documento, medio, tipo, valor):
        _fila(filas, 'cobros', (dia, sucursal, documento, medio.nombre, tipo, valor))
        kpi['cobros'] += valor
        metodos[medio.nombre] += valor
        serie(dia, 'cobros', valor)

    ventas_base = Sale.objects.filter(empresa__in=empresas, estado=Sale.Estado.COMPLETADA)
    if vendedor:
        ventas_base = ventas_base.filter(vendedor=vendedor)
    facturas = ventas_base.filter(fecha__date__range=periodo)
    if metodo:
        facturas = facturas.filter(pagos__metodo_pago=metodo).distinct()
    facturas = facturas.select_related('empresa', 'vendedor').prefetch_related('items__producto')
    for venta in facturas.iterator(chunk_size=300):
        dia, sucursal = _dia(venta.fecha), venta.empresa.nombre_comercial
        factor = venta.total / venta.subtotal if venta.subtotal else CERO
        costo = base = CERO
        descuento = venta.descuento_valor
        for item in venta.items.all():
            importe = item.subtotal * factor
            costo += item.precio_compra * item.cantidad
            descuento += item.descuento
            if item.iva_porcentaje > 0:
                base += item.base_gravable * factor
            if seccion == 'productos':
                producto = productos[item.producto.codigo, item.producto.nombre]
                producto[0] += item.cantidad
                producto[1] += importe
            kpi['unidades'] += item.cantidad
        costo, base = costo.quantize(CENTAVO), base.quantize(CENTAVO)
        kpi['facturas'] += 1
        kpi['ventas'] += venta.total
        kpi['base'] += base
        kpi['iva'] += venta.iva_valor
        kpi['costo'] += costo
        serie(dia, 'ventas', venta.total)
        serie(dia, 'utilidad', venta.total - venta.iva_valor - costo)
        documento = _documento(venta)
        _fila(filas, 'ventas', (dia, sucursal, documento, _persona(venta.vendedor), venta.total,
                               descuento, venta.iva_valor), 'sales:sale_detail', venta.pk)
        _fila(filas, 'iva', (dia, sucursal, documento, 'Venta', base, venta.iva_valor, None),
              'sales:sale_detail', venta.pk)
        neto = venta.total - venta.iva_valor
        _fila(filas, 'ganancias', (dia, sucursal, documento, neto, costo, None, neto - costo),
              'sales:sale_detail', venta.pk)

    pagos = SalePayment.objects.filter(venta__in=ventas_base, venta__fecha__date__range=periodo).select_related(
        'venta__empresa', 'metodo_pago',
    )
    abonos = AbonoCredito.objects.filter(credito__venta__in=ventas_base, fecha__date__range=periodo).select_related(
        'credito__venta__empresa', 'metodo_pago',
    )
    if metodo:
        pagos, abonos = pagos.filter(metodo_pago=metodo), abonos.filter(metodo_pago=metodo)
    for pago in pagos.iterator(chunk_size=500):
        dia, venta = _dia(pago.venta.fecha), pago.venta
        if pago.metodo_pago.codigo not in NO_COBRO:
            cobro(dia, venta.empresa.nombre_comercial, _documento(venta), pago.metodo_pago, 'Pago en venta', pago.valor)
        else:
            kpi['no_cobrado_pos'] += pago.valor
    for abono in abonos.exclude(metodo_pago__codigo__in=NO_COBRO).iterator(chunk_size=500):
        venta = abono.credito.venta
        cobro(_dia(abono.fecha), venta.empresa.nombre_comercial, _documento(venta), abono.metodo_pago,
              'Abono de cartera', abono.valor)

    notas = NotaVenta.objects.filter(empresa__in=empresas, venta__in=ventas_base, fecha__date__range=periodo)
    if metodo:
        notas = notas.filter(Q(metodo_pago=metodo) | Q(metodo_pago__isnull=True, venta__pagos__metodo_pago=metodo)).distinct()
    for nota in notas.select_related('venta__vendedor', 'empresa', 'metodo_pago').prefetch_related(
        'items__item_venta', 'items__producto',
    ).iterator(chunk_size=300):
        dia, sucursal = _dia(nota.fecha), nota.empresa.nombre_comercial
        signo = -1 if nota.tipo == NotaVenta.Tipo.CREDITO else 1
        total, costo, iva, base = signo * nota.valor, CERO, CERO, CERO
        lineas = list(nota.items.all())
        if lineas:
            suma = sum((linea.subtotal for linea in lineas), CERO)
            factor = nota.valor / suma if suma else CERO
            for linea in lineas:
                importe = signo * linea.subtotal * factor
                historico = linea.item_venta
                if historico.iva_porcentaje > 0:
                    impuesto = _impuesto_incluido(importe, historico.iva_porcentaje)
                    iva += impuesto
                    base += importe - impuesto
                if nota.reingresa_stock and historico.movio_inventario:
                    costo += signo * linea.cantidad * historico.precio_compra
                if seccion == 'productos':
                    producto = productos[linea.producto.codigo, linea.producto.nombre]
                    producto[0] += signo * linea.cantidad
                    producto[1] += importe
                kpi['unidades'] += signo * linea.cantidad
        else:
            kpi['notas_sin_iva'] += 1
        base, costo = base.quantize(CENTAVO), costo.quantize(CENTAVO)
        kpi['ventas'] += total
        kpi['iva'] += iva
        kpi['base'] += base
        kpi['costo'] += costo
        serie(dia, 'ventas', total)
        serie(dia, 'utilidad', total - iva - costo)
        _fila(filas, 'ventas', (dia, sucursal, nota.numero, _persona(nota.venta.vendedor), total, None, iva),
              'sales:sale_detail', nota.venta_id)
        _fila(filas, 'iva', (dia, sucursal, nota.numero, nota.get_tipo_display(), base, iva if lineas else None, None),
              'sales:sale_detail', nota.venta_id)
        _fila(filas, 'ganancias', (dia, sucursal, nota.numero, total - iva, costo, None, total - iva - costo),
              'sales:sale_detail', nota.venta_id)
        if nota.metodo_pago_id and nota.metodo_pago.codigo not in NO_COBRO:
            cobro(dia, sucursal, nota.numero, nota.metodo_pago, nota.get_tipo_display(),
                  signo * (nota.valor - nota.valor_a_cartera))

    _operacion(empresas, periodo, filas, kpi, vendedor=vendedor)
    for (codigo, nombre), (unidades, importe) in sorted(productos.items(), key=lambda par: -par[1][0]):
        _fila(filas, 'productos', (codigo, nombre, unidades, importe.quantize(CENTAVO)))
    if seccion in ('ventas', 'cobros', 'iva', 'ganancias'):
        filas[seccion].sort(key=lambda fila: fila['valores'][0], reverse=True)
    kpi['ingreso_neto'] = kpi['ventas'] - kpi['iva']
    kpi['bruta'] = kpi['ingreso_neto'] - kpi['costo']
    kpi['neta'] = kpi['bruta'] - kpi['gastos']
    kpi['iva_saldo'] = kpi['iva'] - kpi['iva_compras']
    for valor in ('bruta', 'neta'):
        if kpi['ingreso_neto'] > 0:
            kpi['margen_' + valor] = (100 * kpi[valor] / kpi['ingreso_neto']).quantize(CENTAVO)
    return filas, dict(kpi), series, metodos


def _operacion(empresas, periodo, filas, kpi, *, vendedor=None):
    if not vendedor:
        compras = Compra.objects.filter(empresa__in=empresas, estado=Compra.Estado.CONFIRMADA).annotate(
            fecha_reporte=Coalesce('fecha_documento', 'fecha_confirmacion__date', 'fecha__date'),
        ).filter(fecha_reporte__range=periodo).select_related('proveedor', 'empresa').order_by('-fecha_reporte', '-pk')
        for compra in compras.iterator(chunk_size=500):
            dia, sucursal = compra.fecha_reporte, compra.empresa.nombre_comercial
            documento = compra.numero_factura_proveedor or f'Compra #{compra.pk}'
            kpi['compras'] += compra.total
            kpi['iva_compras'] += compra.iva_valor
            _fila(filas, 'compras', (dia, sucursal, documento, str(compra.proveedor), compra.iva_valor, compra.total),
                  'purchases:purchase_detail', compra.pk)
            if compra.iva_valor:
                _fila(filas, 'iva', (dia, sucursal, documento, 'Compra', None, None, compra.iva_valor),
                      'purchases:purchase_detail', compra.pk)

        gastos = Gasto.objects.filter(empresa__in=empresas, fecha__range=periodo, estado=Estado.CONFIRMADO)
        for gasto in gastos.select_related('empresa').iterator(chunk_size=500):
            kpi['gastos'] += gasto.valor
            _fila(filas, 'ganancias', (gasto.fecha, gasto.empresa.nombre_comercial, gasto.numero,
                                     None, None, gasto.valor, -gasto.valor), 'ingresos_egresos:gasto_detail', gasto.pk)

    movimientos = CashMovement.objects.filter(
        sesion__empresa__in=empresas, fecha_hora__date__range=periodo,
    ).select_related('sesion__empresa').order_by('-fecha_hora')
    if vendedor:
        movimientos = movimientos.filter(
            Q(venta_relacionada__vendedor=vendedor)
            | Q(venta_relacionada__isnull=True, sesion__usuario=vendedor),
        )
    # El movimiento vinculado a un Gasto formal solo se cuenta en caja.
    vinculados = set()
    if not vendedor:
        gastos_formales = Gasto.objects.filter(empresa__in=empresas, movimiento_caja__isnull=False)
        vinculados = set(gastos_formales.values_list('movimiento_caja_id', flat=True).iterator())
    for mov in movimientos.iterator(chunk_size=500):
        dia, sucursal = _dia(mov.fecha_hora), mov.sesion.empresa.nombre_comercial
        entrada = mov.tipo in CashMovement.TIPOS_QUE_SUMAN
        kpi['caja_ingresos' if entrada else 'caja_egresos'] += mov.valor
        _fila(filas, 'caja', (dia, sucursal, mov.sesion.numero, mov.concepto,
                            mov.valor if entrada else None, None if entrada else mov.valor),
              'cashregister:session_detail', mov.sesion_id)
        if not vendedor and mov.tipo == CashMovement.Tipo.GASTO and mov.pk not in vinculados:
            kpi['gastos'] += mov.valor
            _fila(filas, 'ganancias', (dia, sucursal, mov.concepto, None, None, mov.valor, -mov.valor),
                  'cashregister:session_detail', mov.sesion_id)
    cierres = CashSession.objects.filter(
        empresa__in=empresas, fecha_cierre__date__range=periodo, estado=CashSession.Estado.CERRADA,
    ).select_related('usuario', 'empresa').order_by('-fecha_cierre')
    if vendedor:
        cierres = cierres.filter(usuario=vendedor)
    for sesion in cierres.iterator(chunk_size=500):
        kpi['cierres'] += 1
        kpi['diferencias'] += sesion.diferencia or CERO
        if sesion.diferencia is None:
            kpi['sin_arqueo'] += 1
        _fila(filas, 'cierres', (_dia(sesion.fecha_cierre), sesion.empresa.nombre_comercial, sesion.numero,
                               _persona(sesion.usuario), sesion.efectivo_esperado, sesion.efectivo_contado,
                               sesion.diferencia), 'cashregister:session_detail', sesion.pk)

    if vendedor:
        return

    stock = ProductoEmpresa.objects.filter(empresa__in=empresas, activo=True, producto__inventariable=True)
    stock = stock.select_related('empresa', 'producto').order_by('producto__nombre', 'empresa_id')
    for existencia in stock.iterator(chunk_size=500):
        estado = 'Agotado' if existencia.stock <= 0 else 'Stock bajo' if existencia.stock <= existencia.stock_minimo else 'Disponible'
        kpi['referencias'] += 1
        kpi['alertas'] += int(estado != 'Disponible')
        _fila(filas, 'inventario', (existencia.empresa.nombre_comercial, existencia.producto.codigo,
                                   existencia.producto.nombre, existencia.stock, existencia.stock_minimo, estado))
    if 'inventario' in filas:
        filas['inventario'].sort(key=lambda fila: fila['valores'][-1] == 'Disponible')

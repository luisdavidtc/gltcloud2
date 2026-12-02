"""
Vistas de la app reports (Reportes).

Cada reporte sigue el mismo patrón de 3 pasos, para que la pantalla,
el Excel y el PDF muestren siempre exactamente los mismos datos:

    1. `services.filtrar_<reporte>(request, empresa)` -> aplica los filtros.
    2. Se arman los indicadores/resumen a partir de ese mismo queryset.
    3. La vista HTML renderiza una plantilla; las de "_excel"/"_pdf"
       reciben los mismos filtros (repitiendo el paso 1 y 2) y
       generan la descarga con `core.excel`/`reports.pdf`.

Todo el módulo está restringido a administradores (`ROLES_REPORTES`):
reúne información sensible de varios módulos a la vez (utilidad,
caja, gastos), a diferencia de los reportes que ya tiene cada app por
separado (ej. el listado de Ventas, que sí ven los vendedores).

Auditoría de arquitectura multiempresa: cada vista resuelve la empresa
actual con `reports.tenant_utils.obtener_empresa_actual` y la pasa
explícitamente a cada función de `services.py` — antes de esta
auditoría, el módulo se había construido justo antes de las Entregas
1-2 (que agregaron `empresa` a Product/Client/Proveedor) y nunca se
había actualizado, así que mostraba datos mezclados de todas las
empresas en reportes, PDFs, Excel y tickets.
"""

import csv
from decimal import Decimal
from xml.sax.saxutils import escape

from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, render

from accounts.decorators import role_required
from clients.models import Client
from company.models import PaymentMethod
from company.utils import obtener_configuracion_empresa
from core.excel import exportar_a_excel
from core.modulos import requiere_modulo
from inventory.models import Category
from providers.models import Proveedor
from repairs.models import RepairOrder
from sales.models import Sale

from . import gestion, services
from .formatting import moneda, numero
from .pdf import generar_pdf_reporte
from .tenant_utils import obtener_empresa_actual, obtener_empresas_filtradas

ROLES_REPORTES = ('admin',)


def _requiere_reportes(vista):
    return login_required(role_required(*ROLES_REPORTES)(vista))


# ============================================================
# Índice del módulo
# ============================================================

@login_required
@role_required(*ROLES_REPORTES)
@requiere_modulo('reportes')
def index(request):
    if request.GET.get('catalogo') == '1':
        return render(request, 'reports/index.html', {'seccion_activa': 'reportes'})
    return _dashboard_gestion(request)


# ============================================================
# Dashboard de indicadores
# ============================================================

@login_required
@role_required(*ROLES_REPORTES)
@requiere_modulo('reportes')
def dashboard(request):
    return _dashboard_gestion(request)


def _dashboard_gestion(request):
    sucursales = gestion.sucursales_autorizadas(request)
    formulario = gestion.FiltrosGestion(request, sucursales)
    seccion = request.GET.get('detalle', 'ventas')
    titulo, columnas = gestion.SECCIONES.get(seccion, gestion.SECCIONES['ventas'])
    if seccion not in gestion.SECCIONES:
        seccion = 'ventas'
    contexto = {'formulario': formulario, 'seccion_activa': 'reportes', 'seccion': seccion}
    if formulario.is_valid():
        filtros = formulario.cleaned_data
        empresa_id = filtros['empresa'] or str(request.empresa.pk)
        empresas = [empresa for empresa in sucursales if empresa_id in ('todas', str(empresa.pk))]
        secciones = gestion.SECCIONES
        if filtros['usuario']:
            secciones = {clave: datos for clave, datos in secciones.items() if clave not in ('compras', 'inventario')}
            if seccion not in secciones:
                seccion = 'ventas'
                titulo, columnas = secciones[seccion]
        filas, kpi, series, metodos = gestion.consultar(empresas, filtros, seccion)
        filtrado_ventas = bool(filtros['usuario'] or filtros['metodo_pago'])
        resumenes = {
            'ventas': [('Facturación neta', 'ventas'), ('Facturas', 'facturas'), ('Unidades netas', 'unidades')],
            'cobros': [('Cobros netos', 'cobros'), ('Importe en medios sin cobro', 'no_cobrado_pos')],
            'iva': [('Base gravada', 'base'), ('IVA generado', 'iva'), ('IVA descontable estimado', 'iva_compras')],
            'ganancias': [('Ingreso sin IVA', 'ingreso_neto'), ('Costo de venta', 'costo'),
                          ('Utilidad bruta', 'bruta'), ('Gastos generales', 'gastos')],
            'caja': [('Ingresos de caja', 'caja_ingresos'), ('Egresos de caja', 'caja_egresos')],
            'cierres': [('Cierres', 'cierres'), ('Diferencia neta', 'diferencias'), ('Cierres sin arqueo', 'sin_arqueo')],
            'compras': [('Compras confirmadas', 'compras')],
            'productos': [('Unidades netas', 'unidades')],
            'inventario': [('Referencias por sucursal', 'referencias'), ('Alertas de stock', 'alertas')],
        }
        if not filtrado_ventas:
            resumenes['iva'].append(('Saldo estimado de IVA', 'iva_saldo'))
            resumenes['ganancias'].extend((('Utilidad neta operativa estimada', 'neta'), ('Margen neto', 'margen_neta')))
        resumenes['iva'].append(('Notas sin desglose de IVA', 'notas_sin_iva'))
        resumenes['ganancias'].append(('Margen bruto', 'margen_bruta'))
        metodo = filtros['metodo_pago']
        vendedor = filtros['usuario']
        alcance = [
            f"{filtros['desde']:%d/%m/%Y} al {filtros['hasta']:%d/%m/%Y}",
            'Sucursales: ' + (', '.join(empresa.nombre_comercial for empresa in empresas) or '—'),
            f'Vendedor: {vendedor.get_full_name() or vendedor.username if vendedor else "Todos"}',
            f'Método: {metodo.nombre if metodo else "Todos"}',
        ]
        nota = (
            'Facturación por fecha del documento y cobros por fecha del pago. Con método seleccionado, '
            'la facturación incluye los documentos completos que coinciden y los cobros solo el importe del método. '
            'Compras, gastos, caja e inventario tienen alcance de sucursal. Stock al momento de consultar. '
            'IVA descontable estimado con el IVA de compras confirmadas. '
            'Los ajustes sin desglose tributario se incluyen en ventas con IVA sin clasificar.'
        )
        if vendedor:
            resumenes['iva'] = [fila for fila in resumenes['iva'] if fila[1] != 'iva_compras']
            resumenes['ganancias'] = [fila for fila in resumenes['ganancias'] if fila[1] != 'gastos']
            nota = (
                'El filtro de vendedor muestra sus ventas, cobros, movimientos de caja asociados y cierres propios. '
                'Compras, gastos generales e inventario están disponibles con Todos los vendedores.'
            )
        contexto['seccion'] = seccion
        resumen = [(etiqueta, kpi.get(clave) if clave.startswith('margen_') else kpi.get(clave, 0))
                   for etiqueta, clave in resumenes[seccion]]
        formato = request.GET.get('exportar')
        if formato in ('csv', 'excel', 'pdf'):
            return _exportar_gestion(request, formato, seccion, titulo, columnas, filas[seccion], resumen, alcance, nota)
        contexto.update({
            'filtros': filtros, 'kpi': kpi, 'filtrado_ventas': filtrado_ventas, 'nota_alcance': nota,
            'alcance': alcance, 'titulo_detalle': titulo, 'columnas': columnas, 'resumen': resumen,
            'secciones': [(clave, datos[0]) for clave, datos in secciones.items()],
            'pagina': Paginator(filas[seccion], 25).get_page(request.GET.get('pagina')),
            'enlaces_activos': len(empresas) == 1 and empresas[0].pk == request.empresa.pk,
            'graficas': {
                'tendencia': [{'fecha': fecha.isoformat(), **{clave: float(monto) for clave, monto in datos.items()}}
                              for fecha, datos in sorted(series.items())],
                'metodos': [{'nombre': nombre, 'total': float(monto)} for nombre, monto in sorted(metodos.items())],
            },
        })
    return render(request, 'reports/dashboard.html', contexto)


def _exportar_gestion(request, formato, seccion, titulo, columnas, filas, resumen, alcance, nota):
    nombre = f'reporte-{seccion}'

    def celda(valor):
        if isinstance(valor, str) and valor.lstrip().startswith(('=', '+', '-', '@')):
            return "'" + valor
        return valor

    valores = [fila['valores'] for fila in filas]
    if formato == 'pdf':
        from reportlab.lib.styles import getSampleStyleSheet
        from reportlab.platypus import Paragraph

        estilo_celda = getSampleStyleSheet()['Normal'].clone('DetalleGestion', fontSize=8, leading=10)
        config = obtener_configuracion_empresa(request.empresa)
        return generar_pdf_reporte(
            titulo, config, list(columnas),
            [[Paragraph(escape(valor), estilo_celda) if isinstance(valor, str)
              else '—' if valor is None else str(valor) for valor in fila] for fila in valores], nombre,
            filtros_aplicados=[escape(filtro) for filtro in alcance],
            resumen=[[etiqueta, str(valor) if valor is not None else '—'] for etiqueta, valor in resumen],
            nota=nota, apaisado=True,
        )
    datos = [[celda(valor) for valor in fila] for fila in valores]
    datos.append([])
    datos.append(['Indicador', 'Valor'])
    datos.extend(resumen)
    datos.append([])
    datos.extend([filtro] for filtro in alcance)
    datos.append([nota])
    if formato == 'excel':
        return exportar_a_excel(nombre, columnas, datos, nombre_hoja=titulo)
    respuesta = HttpResponse(content_type='text/csv; charset=utf-8')
    respuesta['Content-Disposition'] = f'attachment; filename="{nombre}.csv"'
    respuesta.write('\ufeff')
    escritor = csv.writer(respuesta)
    escritor.writerow(columnas)
    escritor.writerows(datos)
    return respuesta


# ============================================================
# Ventas del día
# ============================================================

def _contexto_ventas(request, modo):
    empresas = obtener_empresas_filtradas(request)
    ventas, filtros = services.filtrar_ventas(request, empresas, modo=modo)
    resumen = services.resumen_ventas(ventas)
    return ventas, filtros, resumen


@login_required
@role_required(*ROLES_REPORTES)
def ventas_dia(request):
    empresas = obtener_empresas_filtradas(request)
    ventas, filtros, resumen = _contexto_ventas(request, modo='dia')
    contexto = {
        'ventas': ventas, 'filtros': filtros, 'resumen': resumen,
        'usuarios': services.usuarios_vendedores(empresas),
        'metodos_pago': PaymentMethod.objects.filter(company__empresa__in=empresas).order_by('orden', 'nombre'),
        'seccion_activa': 'reportes',
    }
    return render(request, 'reports/ventas_dia.html', contexto)


@_requiere_reportes
def ventas_dia_excel(request):
    ventas, filtros, resumen = _contexto_ventas(request, modo='dia')
    encabezados = ['Factura', 'Fecha', 'Cliente', 'Vendedor', 'Método de pago', 'Total', 'Ganancia']
    filas = [
        [
            v.numero_factura or v.numero, v.fecha.strftime('%d/%m/%Y %H:%M'), v.cliente.nombre_completo,
            v.vendedor.get_full_name() if v.vendedor else '—', v.forma_pago_display,
            numero(v.total), numero(v.ganancia),
        ]
        for v in ventas
    ]
    return exportar_a_excel('ventas_del_dia', encabezados, filas, nombre_hoja='Ventas del día')


@_requiere_reportes
def ventas_dia_pdf(request):
    empresas = obtener_empresas_filtradas(request)
    empresa_actual = obtener_empresa_actual(request)
    ventas, filtros, resumen = _contexto_ventas(request, modo='dia')
    config = obtener_configuracion_empresa(empresa_actual)
    columnas = ['Factura', 'Hora', 'Cliente', 'Vendedor', 'Pago', 'Total']
    filas = [
        [
            v.numero_factura or v.numero, v.fecha.strftime('%H:%M'), v.cliente.nombre_completo,
            v.vendedor.get_full_name() if v.vendedor else '—', v.forma_pago_display, moneda(config, v.total),
        ]
        for v in ventas
    ]
    resumen_pdf = [
        ['Total ventas', moneda(config, resumen['total_ventas'])],
        ['Cantidad de facturas', str(resumen['cantidad_facturas'])],
        ['Productos vendidos (unidades)', str(resumen['productos_vendidos'])],
        ['Utilidad', moneda(config, resumen['utilidad'])],
    ] + [[f"  {m['etiqueta']}", moneda(config, m['total'])] for m in resumen['desglose_metodo_pago']]
    resumen_pdf += (
        [['Base gravable', moneda(config, resumen['base_gravable_total'])],
         ['IVA', moneda(config, resumen['iva_total'])]]
        + [[f"  {i['etiqueta']}", moneda(config, i['iva'])] for i in resumen['desglose_iva']]
    )
    return generar_pdf_reporte(
        'Ventas del Día', config, columnas, filas, 'ventas_del_dia',
        subtitulo=f"Fecha: {filtros['fecha']}", resumen=resumen_pdf,
        alinear_derecha=[5],
    )


@_requiere_reportes
def ventas_dia_ticket(request):
    """Ticket térmico con el resumen de ventas del día, para imprimir
    en la impresora POS al cierre de jornada (mismo layout/CSS que el
    resto de comprobantes imprimibles del ERP, ver `static/css/print.css`)."""
    empresas = obtener_empresas_filtradas(request)
    empresa_actual = obtener_empresa_actual(request)
    ventas, filtros, resumen = _contexto_ventas(request, modo='dia')
    config = obtener_configuracion_empresa(empresa_actual)
    contexto = {
        'titulo': 'VENTAS DEL DÍA',
        'subtitulo': filtros['fecha'],
        'ventas': ventas,
        'resumen': resumen,
        'empresa': config['empresa'],
        'branding': config['branding'],
        'impresion': config['impresion'],
    }
    return render(request, 'reports/ventas_dia_ticket.html', contexto)


# ============================================================
# Ventas por rango de fechas
# ============================================================

@login_required
@role_required(*ROLES_REPORTES)
def ventas_rango(request):
    empresas = obtener_empresas_filtradas(request)
    ventas, filtros, resumen = _contexto_ventas(request, modo='rango')
    contexto = {
        'ventas': ventas, 'filtros': filtros, 'resumen': resumen,
        'usuarios': services.usuarios_vendedores(empresas),
        'metodos_pago': PaymentMethod.objects.filter(company__empresa__in=empresas).order_by('orden', 'nombre'),
        'seccion_activa': 'reportes',
    }
    return render(request, 'reports/ventas_rango.html', contexto)


@_requiere_reportes
def ventas_rango_excel(request):
    ventas, filtros, resumen = _contexto_ventas(request, modo='rango')
    encabezados = ['Factura', 'Fecha', 'Cliente', 'Vendedor', 'Método de pago', 'Estado', 'Total', 'Ganancia']
    filas = [
        [
            v.numero_factura or v.numero, v.fecha.strftime('%d/%m/%Y %H:%M'), v.cliente.nombre_completo,
            v.vendedor.get_full_name() if v.vendedor else '—', v.forma_pago_display,
            v.get_estado_display(), numero(v.total), numero(v.ganancia),
        ]
        for v in ventas
    ]
    return exportar_a_excel('ventas_por_rango', encabezados, filas, nombre_hoja='Ventas')


@_requiere_reportes
def ventas_rango_pdf(request):
    empresas = obtener_empresas_filtradas(request)
    empresa_actual = obtener_empresa_actual(request)
    ventas, filtros, resumen = _contexto_ventas(request, modo='rango')
    config = obtener_configuracion_empresa(empresa_actual)
    columnas = ['Factura', 'Fecha', 'Cliente', 'Vendedor', 'Pago', 'Total']
    filas = [
        [
            v.numero_factura or v.numero, v.fecha.strftime('%d/%m/%Y'), v.cliente.nombre_completo,
            v.vendedor.get_full_name() if v.vendedor else '—', v.forma_pago_display, moneda(config, v.total),
        ]
        for v in ventas
    ]
    resumen_pdf = [
        ['Total ventas', moneda(config, resumen['total_ventas'])],
        ['Cantidad de facturas', str(resumen['cantidad_facturas'])],
        ['Productos vendidos (unidades)', str(resumen['productos_vendidos'])],
        ['Utilidad', moneda(config, resumen['utilidad'])],
    ] + [[f"  {m['etiqueta']}", moneda(config, m['total'])] for m in resumen['desglose_metodo_pago']]
    resumen_pdf += (
        [['Base gravable', moneda(config, resumen['base_gravable_total'])],
         ['IVA', moneda(config, resumen['iva_total'])]]
        + [[f"  {i['etiqueta']}", moneda(config, i['iva'])] for i in resumen['desglose_iva']]
    )
    rango = f"Del {filtros['desde'] or '—'} al {filtros['hasta'] or '—'}"
    return generar_pdf_reporte(
        'Ventas por Rango de Fechas', config, columnas, filas, 'ventas_por_rango',
        subtitulo=rango, resumen=resumen_pdf, alinear_derecha=[5],
    )


# ============================================================
# Productos más vendidos
# ============================================================

def _contexto_top_productos(request, limite):
    empresas = obtener_empresas_filtradas(request)
    ventas, filtros = services.filtrar_ventas(request, empresas, modo='rango')
    productos = list(services.top_productos_vendidos(ventas, limite=limite))
    return productos, filtros


@login_required
@role_required(*ROLES_REPORTES)
def top_productos(request):
    productos, filtros = _contexto_top_productos(request, limite=50)
    contexto = {
        'productos': productos, 'filtros': filtros,
        'usuarios': services.usuarios_vendedores(obtener_empresas_filtradas(request)),
        'seccion_activa': 'reportes',
    }
    return render(request, 'reports/top_productos.html', contexto)


@_requiere_reportes
def top_productos_excel(request):
    productos, filtros = _contexto_top_productos(request, limite=None)
    encabezados = ['Código', 'Producto', 'Categoría', 'Unidades vendidas', 'Total vendido', 'Utilidad']
    filas = [
        [
            p['producto__codigo'], p['producto__nombre'], p['producto__categoria__nombre'] or '—',
            p['unidades'], numero(p['total_vendido']), numero(p['utilidad']),
        ]
        for p in productos
    ]
    return exportar_a_excel('productos_mas_vendidos', encabezados, filas, nombre_hoja='Top productos')


@_requiere_reportes
def top_productos_pdf(request):
    empresas = obtener_empresas_filtradas(request)
    empresa_actual = obtener_empresa_actual(request)
    productos, filtros = _contexto_top_productos(request, limite=None)
    config = obtener_configuracion_empresa(empresa_actual)
    columnas = ['Código', 'Producto', 'Categoría', 'Unidades', 'Total vendido', 'Utilidad']
    filas = [
        [
            p['producto__codigo'], p['producto__nombre'], p['producto__categoria__nombre'] or '—',
            str(p['unidades']), moneda(config, p['total_vendido']), moneda(config, p['utilidad']),
        ]
        for p in productos
    ]
    rango = f"Del {filtros['desde'] or '—'} al {filtros['hasta'] or '—'}"
    return generar_pdf_reporte(
        'Productos Más Vendidos', config, columnas, filas, 'productos_mas_vendidos',
        subtitulo=rango, alinear_derecha=[3, 4, 5], apaisado=True,
    )


# ============================================================
# Inventario
# ============================================================

@login_required
@role_required(*ROLES_REPORTES)
def inventario(request):
    empresas = obtener_empresas_filtradas(request)
    productos, filtros = services.filtrar_inventario(request, empresas)
    resumen = services.resumen_inventario(empresas)
    contexto = {
        'productos': productos, 'filtros': filtros, 'resumen': resumen,
        'categorias': Category.objects.filter(empresa__in=empresas),
        'seccion_activa': 'reportes',
    }
    return render(request, 'reports/inventario.html', contexto)


@_requiere_reportes
def inventario_excel(request):
    empresas = obtener_empresas_filtradas(request)
    productos, filtros = services.filtrar_inventario(request, empresas)
    encabezados = ['Código', 'Producto', 'Categoría', 'Stock', 'Stock mínimo', 'Precio compra', 'Precio venta', 'Estado']
    filas = [
        [
            p.codigo, p.nombre, p.categoria.nombre, p.stock, p.stock_minimo,
            numero(p.precio_compra), numero(p.precio_venta),
            'Agotado' if p.stock == 0 else ('Bajo stock' if p.stock_bajo else 'Normal'),
        ]
        for p in productos
    ]
    return exportar_a_excel('inventario', encabezados, filas, nombre_hoja='Inventario')


@_requiere_reportes
def inventario_pdf(request):
    empresas = obtener_empresas_filtradas(request)
    empresa_actual = obtener_empresa_actual(request)
    productos, filtros = services.filtrar_inventario(request, empresas)
    resumen = services.resumen_inventario(empresas)
    config = obtener_configuracion_empresa(empresa_actual)
    columnas = ['Código', 'Producto', 'Categoría', 'Stock', 'Mínimo', 'Estado']
    filas = []
    for p in productos:
        estado = 'Agotado' if p.stock == 0 else ('Bajo stock' if p.stock_bajo else 'Normal')
        filas.append([p.codigo, p.nombre, p.categoria.nombre, str(p.stock), str(p.stock_minimo), estado])
    resumen_pdf = [
        ['Total de productos', str(resumen['total_productos'])],
        ['Unidades en stock', str(resumen['unidades_totales'])],
        ['Valor inventario (compra)', moneda(config, resumen['valor_inventario_compra'])],
        ['Valor inventario (venta)', moneda(config, resumen['valor_inventario_venta'])],
        ['Productos con bajo stock', str(resumen['bajo_stock'])],
        ['Productos agotados', str(resumen['agotados'])],
    ]
    return generar_pdf_reporte(
        'Reporte de Inventario', config, columnas, filas, 'inventario',
        resumen=resumen_pdf, alinear_derecha=[3, 4], apaisado=True,
    )


# ============================================================
# Clientes
# ============================================================

@login_required
@role_required(*ROLES_REPORTES)
def clientes(request):
    empresas = obtener_empresas_filtradas(request)
    lista_clientes, filtros = services.filtrar_clientes(request, empresas)
    contexto = {
        'clientes': lista_clientes, 'filtros': filtros,
        'seccion_activa': 'reportes',
    }
    return render(request, 'reports/clientes.html', contexto)


@login_required
@role_required(*ROLES_REPORTES)
def cliente_historial(request, pk):
    """Historial de compras de un cliente puntual (usado desde el
    reporte de Clientes, ej. como panel/fila expandida vía AJAX o
    enlace directo). Solo si el cliente pertenece a alguna de las
    empresas incluidas en el filtro actual (Fase M)."""
    empresas = obtener_empresas_filtradas(request)
    cliente = get_object_or_404(Client, pk=pk, empresa__in=empresas)
    ventas = services.historial_compras_cliente(cliente)
    contexto = {'cliente': cliente, 'ventas': ventas, 'seccion_activa': 'reportes'}
    return render(request, 'reports/cliente_historial.html', contexto)


@_requiere_reportes
def clientes_excel(request):
    empresas = obtener_empresas_filtradas(request)
    lista_clientes, filtros = services.filtrar_clientes(request, empresas)
    encabezados = ['Cliente', 'Documento', 'Teléfono', 'Cantidad de compras', 'Total comprado', 'Deuda pendiente']
    filas = [
        [
            c.nombre_completo, c.documento, c.telefono, c.cantidad_compras, numero(c.total_compras),
            'No aplica (el ERP no registra ventas a crédito)',
        ]
        for c in lista_clientes
    ]
    return exportar_a_excel('clientes', encabezados, filas, nombre_hoja='Clientes')


@_requiere_reportes
def clientes_pdf(request):
    empresas = obtener_empresas_filtradas(request)
    empresa_actual = obtener_empresa_actual(request)
    lista_clientes, filtros = services.filtrar_clientes(request, empresas)
    config = obtener_configuracion_empresa(empresa_actual)
    columnas = ['Cliente', 'Documento', 'Compras', 'Total comprado']
    filas = [
        [c.nombre_completo, c.documento, str(c.cantidad_compras), moneda(config, c.total_compras)]
        for c in lista_clientes
    ]
    rango = f"Del {filtros['desde'] or 'siempre'} al {filtros['hasta'] or 'hoy'}"
    return generar_pdf_reporte(
        'Reporte de Clientes', config, columnas, filas, 'clientes',
        subtitulo=rango, alinear_derecha=[2, 3],
        nota=(
            'Deuda de clientes: no aplica. Este ERP no registra ventas a crédito ni '
            'cuentas por cobrar; todas las ventas listadas en Ventas se consideran pagadas.'
        ),
    )


# ============================================================
# Proveedores y compras
# ============================================================

@login_required
@role_required(*ROLES_REPORTES)
def proveedores(request):
    empresas = obtener_empresas_filtradas(request)
    lista_proveedores, filtros = services.filtrar_proveedores(request, empresas)
    contexto = {
        'proveedores': lista_proveedores, 'filtros': filtros,
        'estados': Proveedor.Estado.choices,
        'seccion_activa': 'reportes',
    }
    return render(request, 'reports/proveedores.html', contexto)


@_requiere_reportes
def proveedores_excel(request):
    empresas = obtener_empresas_filtradas(request)
    lista_proveedores, filtros = services.filtrar_proveedores(request, empresas)
    encabezados = ['Razón social', 'NIT', 'Ciudad', 'Estado', 'Contacto', 'Teléfono', 'Compras registradas']
    filas = [
        [p.razon_social, p.nit, p.ciudad, p.get_estado_display(), p.persona_contacto, p.telefono or p.celular, 0]
        for p in lista_proveedores
    ]
    return exportar_a_excel('proveedores', encabezados, filas, nombre_hoja='Proveedores')


@_requiere_reportes
def proveedores_pdf(request):
    empresas = obtener_empresas_filtradas(request)
    empresa_actual = obtener_empresa_actual(request)
    lista_proveedores, filtros = services.filtrar_proveedores(request, empresas)
    config = obtener_configuracion_empresa(empresa_actual)
    columnas = ['Razón social', 'NIT', 'Ciudad', 'Estado', 'Compras registradas']
    filas = [[p.razon_social, p.nit, p.ciudad or '—', p.get_estado_display(), '0'] for p in lista_proveedores]
    return generar_pdf_reporte(
        'Proveedores y Compras', config, columnas, filas, 'proveedores', alinear_derecha=[4],
        nota=(
            'El módulo de Compras aún no está implementado en este ERP (previsto para una fase '
            'posterior, ver README). Este reporte lista los proveedores registrados; en cuanto '
            'exista el modelo de Compras, sus totales aparecerán aquí automáticamente.'
        ),
    )


# ============================================================
# Caja
# ============================================================

@login_required
@role_required(*ROLES_REPORTES)
def caja(request):
    empresas = obtener_empresas_filtradas(request)
    filas, resumen, filtros = services.filtrar_caja(request, empresas)
    contexto = {
        'filas': filas, 'resumen': resumen, 'filtros': filtros,
        'usuarios': services.usuarios_vendedores(empresas),
        'seccion_activa': 'reportes',
    }
    return render(request, 'reports/caja.html', contexto)


@_requiere_reportes
def caja_excel(request):
    empresas = obtener_empresas_filtradas(request)
    filas, resumen, filtros = services.filtrar_caja(request, empresas)
    encabezados = ['Sesión', 'Usuario', 'Apertura', 'Cierre', 'Estado', 'Saldo inicial', 'Ingresos', 'Egresos', 'Saldo actual']
    datos = [
        [
            f['sesion'].numero, f['sesion'].usuario.get_full_name() or f['sesion'].usuario.username,
            f['sesion'].fecha_apertura.strftime('%d/%m/%Y %H:%M'),
            f['sesion'].fecha_cierre.strftime('%d/%m/%Y %H:%M') if f['sesion'].fecha_cierre else '—',
            f['sesion'].get_estado_display(), numero(f['saldo_inicial']), numero(f['total_ingresos']),
            numero(f['total_egresos']), numero(f['saldo_actual']),
        ]
        for f in filas
    ]
    return exportar_a_excel('reporte_caja', encabezados, datos, nombre_hoja='Caja')


@_requiere_reportes
def caja_pdf(request):
    empresas = obtener_empresas_filtradas(request)
    empresa_actual = obtener_empresa_actual(request)
    filas, resumen, filtros = services.filtrar_caja(request, empresas)
    config = obtener_configuracion_empresa(empresa_actual)
    columnas = ['Sesión', 'Usuario', 'Apertura', 'Cierre', 'Estado', 'Saldo final']
    datos = [
        [
            f['sesion'].numero, f['sesion'].usuario.get_full_name() or f['sesion'].usuario.username,
            f['sesion'].fecha_apertura.strftime('%d/%m/%Y %H:%M'),
            f['sesion'].fecha_cierre.strftime('%d/%m/%Y %H:%M') if f['sesion'].fecha_cierre else '—',
            f['sesion'].get_estado_display(), moneda(config, f['saldo_actual']),
        ]
        for f in filas
    ]
    resumen_pdf = [
        ['Sesiones', str(resumen['cantidad_sesiones'])],
        ['Saldo inicial total', moneda(config, resumen['total_saldo_inicial'])],
        ['Total ingresos', moneda(config, resumen['total_ingresos'])],
        ['Total egresos', moneda(config, resumen['total_egresos'])],
        ['Saldo final total', moneda(config, resumen['total_saldo_final'])],
    ]
    rango = f"Del {filtros['desde'] or '—'} al {filtros['hasta'] or '—'}"
    return generar_pdf_reporte(
        'Reporte de Caja', config, columnas, datos, 'reporte_caja',
        subtitulo=rango, resumen=resumen_pdf, alinear_derecha=[5], apaisado=True,
    )


@_requiere_reportes
def caja_ticket(request):
    """Resumen de caja en formato ticket térmico, para un corte rápido
    de varias sesiones (distinto del ticket de cierre de una sola
    sesión, que ya existe en `cashregister:session_close_ticket`)."""
    empresas = obtener_empresas_filtradas(request)
    empresa_actual = obtener_empresa_actual(request)
    filas, resumen, filtros = services.filtrar_caja(request, empresas)
    config = obtener_configuracion_empresa(empresa_actual)
    contexto = {
        'titulo': 'REPORTE DE CAJA',
        'subtitulo': f"{filtros['desde'] or '—'} a {filtros['hasta'] or '—'}",
        'filas': filas, 'resumen': resumen,
        'empresa': config['empresa'], 'branding': config['branding'], 'impresion': config['impresion'],
    }
    return render(request, 'reports/caja_ticket.html', contexto)


# ============================================================
# Gastos
# ============================================================

@login_required
@role_required(*ROLES_REPORTES)
def gastos(request):
    empresas = obtener_empresas_filtradas(request)
    lista_gastos, filtros = services.filtrar_gastos(request, empresas)
    por_categoria = services.resumen_gastos_por_categoria(lista_gastos)
    total_gastos = sum((g.valor for g in lista_gastos), Decimal('0'))
    contexto = {
        'gastos': lista_gastos, 'por_categoria': por_categoria, 'total_gastos': total_gastos,
        'filtros': filtros, 'usuarios': services.usuarios_vendedores(empresas),
        'seccion_activa': 'reportes',
    }
    return render(request, 'reports/gastos.html', contexto)


@_requiere_reportes
def gastos_excel(request):
    empresas = obtener_empresas_filtradas(request)
    lista_gastos, filtros = services.filtrar_gastos(request, empresas)
    encabezados = ['Fecha', 'Categoría (concepto)', 'Usuario', 'Sesión de caja', 'Valor', 'Descripción']
    filas = [
        [
            g.fecha_hora.strftime('%d/%m/%Y %H:%M'), g.concepto,
            g.usuario.get_full_name() or g.usuario.username, g.sesion.numero,
            numero(g.valor), g.descripcion,
        ]
        for g in lista_gastos
    ]
    return exportar_a_excel('gastos', encabezados, filas, nombre_hoja='Gastos')


@_requiere_reportes
def gastos_pdf(request):
    empresas = obtener_empresas_filtradas(request)
    empresa_actual = obtener_empresa_actual(request)
    lista_gastos, filtros = services.filtrar_gastos(request, empresas)
    por_categoria = services.resumen_gastos_por_categoria(lista_gastos)
    total_gastos = sum((g.valor for g in lista_gastos), Decimal('0'))
    config = obtener_configuracion_empresa(empresa_actual)
    columnas = ['Fecha', 'Categoría (concepto)', 'Usuario', 'Valor']
    filas = [
        [g.fecha_hora.strftime('%d/%m/%Y %H:%M'), g.concepto, g.usuario.get_full_name() or g.usuario.username, moneda(config, g.valor)]
        for g in lista_gastos
    ]
    resumen_pdf = [['Total de gastos', moneda(config, total_gastos)]]
    resumen_pdf += [[f"  {c['concepto']}", moneda(config, c['total'])] for c in por_categoria]
    rango = f"Del {filtros['desde'] or '—'} al {filtros['hasta'] or '—'}"
    return generar_pdf_reporte(
        'Reporte de Gastos', config, columnas, filas, 'gastos',
        subtitulo=rango, resumen=resumen_pdf, alinear_derecha=[3],
        nota='Categoría = campo "Concepto" del movimiento de caja (Caja no tiene un campo de categoría independiente).',
    )


# ============================================================
# Reparaciones / Servicio técnico
# ============================================================

@login_required
@role_required(*ROLES_REPORTES)
def reparaciones(request):
    empresas = obtener_empresas_filtradas(request)
    ordenes, filtros = services.filtrar_reparaciones(request, empresas)
    resumen = services.resumen_reparaciones(ordenes)
    contexto = {
        'ordenes': ordenes, 'resumen': resumen, 'filtros': filtros,
        'tecnicos': services.tecnicos(empresas),
        'estados': RepairOrder.Estado.choices,
        'seccion_activa': 'reportes',
    }
    return render(request, 'reports/reparaciones.html', contexto)


@_requiere_reportes
def reparaciones_excel(request):
    empresas = obtener_empresas_filtradas(request)
    ordenes, filtros = services.filtrar_reparaciones(request, empresas)
    encabezados = ['N.º Orden', 'Fecha recepción', 'Cliente', 'Equipo', 'Técnico', 'Estado', 'Fecha entrega', 'Total']
    filas = [
        [
            o.numero_orden, o.fecha_recepcion.strftime('%d/%m/%Y %H:%M'), o.cliente.nombre_completo, o.equipo,
            o.tecnico.get_full_name() if o.tecnico else '—', o.get_estado_display(),
            o.fecha_entrega.strftime('%d/%m/%Y %H:%M') if o.fecha_entrega else '—', numero(o.total),
        ]
        for o in ordenes
    ]
    return exportar_a_excel('reparaciones', encabezados, filas, nombre_hoja='Servicio Técnico')


@_requiere_reportes
def reparaciones_pdf(request):
    empresas = obtener_empresas_filtradas(request)
    empresa_actual = obtener_empresa_actual(request)
    ordenes, filtros = services.filtrar_reparaciones(request, empresas)
    resumen = services.resumen_reparaciones(ordenes)
    config = obtener_configuracion_empresa(empresa_actual)
    columnas = ['N.º Orden', 'Fecha', 'Cliente', 'Equipo', 'Técnico', 'Estado']
    filas = [
        [
            o.numero_orden, o.fecha_recepcion.strftime('%d/%m/%Y'), o.cliente.nombre_completo, o.equipo,
            o.tecnico.get_full_name() if o.tecnico else '—', o.get_estado_display(),
        ]
        for o in ordenes
    ]
    resumen_pdf = [
        ['Órdenes ingresadas', str(resumen['total'])],
        ['Entregadas', str(resumen['entregadas'])],
        ['Pendientes', str(resumen['pendientes'])],
    ] + [
        [f"  {t['tecnico__first_name'] or t['tecnico__username']}", f"{t['cantidad']} ({t['entregadas']} entregadas)"]
        for t in resumen['por_tecnico']
    ]
    rango = f"Del {filtros['desde'] or '—'} al {filtros['hasta'] or '—'}"
    return generar_pdf_reporte(
        'Reporte de Servicio Técnico', config, columnas, filas, 'reparaciones',
        subtitulo=rango, resumen=resumen_pdf, apaisado=True,
    )

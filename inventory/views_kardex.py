"""Vistas del Kardex de inventario (solo lectura salvo la conciliación).

Todo se calcula en `inventory.kardex` a partir del historial inmutable de
movimientos. Aquí solo se valida el acceso (empresa/sucursal, rol, módulo), se
leen los filtros, se muestran las pantallas y se exporta a Excel / PDF.
"""

from datetime import date
from decimal import Decimal

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Q
from django.http import Http404, JsonResponse
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.http import require_GET, require_POST

from accounts.decorators import role_required
from core.modulos import empresa_tiene_modulo, requiere_modulo

from . import kardex as kx
from .cantidades import cantidad_json
from .models import Bodega, ProductoEmpresa

ROLES_KARDEX = ('admin', 'inventario', 'gerente', 'contador')
ROLES_CONCILIAR = ('admin', 'inventario')
FILAS_POR_PAGINA = 50


def _fecha(valor):
    try:
        return date.fromisoformat(valor) if valor else None
    except ValueError:
        return None


def _grupo(empresa):
    return empresa.empresa_principal_id or empresa.pk


def _sucursales_consultables(request):
    """Empresas (matriz + sucursales de su mismo grupo) cuyo Kardex puede ver
    el usuario: acceso a la empresa, rol permitido en ella y módulo activo."""
    activa = request.empresa
    visibles = []
    for e in request.user.empresas_accesibles.select_related('empresa_principal').order_by('nombre_comercial'):
        if _grupo(e) != _grupo(activa) and e.pk != activa.pk:
            continue
        if e.pk != activa.pk and (request.user.rol_en(e) not in ROLES_KARDEX or not empresa_tiene_modulo(e, 'inventario')):
            continue
        visibles.append(e)
    if all(e.pk != activa.pk for e in visibles):
        visibles.insert(0, activa)
    return visibles


def _parametros(request):
    """Lee y valida los filtros. Un valor no permitido (otra empresa, bodega
    ajena…) se ignora: nunca se muestra información de otra empresa."""
    sucursales = _sucursales_consultables(request)
    empresa = request.empresa
    sid = request.GET.get('sucursal', '')
    if sid.isdigit():
        empresa = next((e for e in sucursales if e.pk == int(sid)), request.empresa)
    bodegas = list(Bodega.objects.filter(empresa=empresa).order_by('-es_principal', 'nombre'))
    bodega = None
    bid = request.GET.get('bodega', '')
    if bid.isdigit():
        bodega = next((b for b in bodegas if b.pk == int(bid)), None)
    pe = None
    pid = request.GET.get('producto', '')
    if pid.isdigit():
        pe = (ProductoEmpresa.objects.filter(empresa=empresa, producto_id=int(pid))
              .select_related('producto', 'producto__categoria').first())
    tipo = request.GET.get('tipo', '')
    if tipo not in kx.TIPOS_DICT:
        tipo = ''
    return {
        'empresa': empresa, 'sucursales': sucursales, 'bodegas': bodegas, 'bodega': bodega, 'pe': pe,
        'desde': _fecha(request.GET.get('desde')), 'hasta': _fecha(request.GET.get('hasta')), 'tipo': tipo,
        'q': request.GET.get('q', '').strip(), 'estado': request.GET.get('estado', ''),
    }


def _filtros_template(request, p):
    return {
        'sucursal': str(p['empresa'].pk), 'bodega': str(p['bodega'].pk) if p['bodega'] else '',
        'producto': str(p['pe'].producto_id) if p['pe'] else '', 'tipo': p['tipo'],
        'desde': request.GET.get('desde', ''), 'hasta': request.GET.get('hasta', ''),
        'q': p['q'], 'estado': p['estado'],
    }


ESTADOS = [('ok', 'Cuadrado'), ('descuadre', 'Con descuadre'), ('sin_historial', 'Sin historial'),
           ('sin_movimientos', 'Sin movimientos')]


def _resumen_qs(p):
    qs = kx.resumen_existencias(p['empresa'])
    if p['q']:
        qs = qs.filter(Q(producto__nombre__icontains=p['q']) | Q(producto__codigo__icontains=p['q']))
    filas = []
    for pe in qs.order_by('producto__nombre'):
        pe.estado_kardex = kx.estado_resumen(pe)
        pe.valor = (Decimal(pe.stock) * (pe.costo_promedio or Decimal('0'))).quantize(Decimal('0.01'))
        if not p['estado'] or p['estado'] == pe.estado_kardex:
            filas.append(pe)
    return filas


@login_required
@role_required(*ROLES_KARDEX)
@requiere_modulo('inventario')
def kardex(request):
    p = _parametros(request)
    ctx = {
        'titulo': 'Kardex de inventario', 'seccion_activa': 'inventario', 'empresa': p['empresa'],
        'sucursales': p['sucursales'], 'bodegas': p['bodegas'], 'bodega': p['bodega'], 'tipos': kx.TIPOS,
        'estados': ESTADOS, 'filtros': _filtros_template(request, p), 'pe': p['pe'],
        'puede_conciliar': request.user.rol_en(p['empresa']) in ROLES_CONCILIAR,
    }
    params = request.GET.copy()
    params.pop('page', None)
    ctx['querystring'] = params.urlencode()
    if p['pe']:
        res = kx.construir(p['empresa'], p['pe'].producto, desde=p['desde'], hasta=p['hasta'],
                           bodega=p['bodega'], tipo=p['tipo'] or None)
        ctx['res'] = res
        ctx['pagina'] = Paginator(res.filas, FILAS_POR_PAGINA).get_page(request.GET.get('page'))
        ctx['conc'] = kx.conciliacion(p['empresa'], p['pe'].producto, p['pe'])
    else:
        filas = _resumen_qs(p)
        ctx['pagina'] = Paginator(filas, FILAS_POR_PAGINA).get_page(request.GET.get('page'))
        ctx['total_valor'] = sum((f.valor for f in filas), Decimal('0'))
        ctx['n_descuadres'] = sum(1 for f in filas if f.estado_kardex in ('descuadre', 'sin_historial'))
    return render(request, 'inventory/kardex.html', ctx)


@login_required
@role_required(*ROLES_KARDEX)
@requiere_modulo('inventario')
@require_GET
def kardex_producto_search(request):
    """Autocompletado de productos (JSON) de la empresa/sucursal consultada."""
    p = _parametros(request)
    q = request.GET.get('q', '').strip()
    qs = ProductoEmpresa.objects.filter(empresa=p['empresa']).select_related('producto')
    if q:
        qs = qs.filter(Q(producto__nombre__icontains=q) | Q(producto__codigo__icontains=q))
    return JsonResponse({'resultados': [
        {'id': pe.producto_id, 'codigo': pe.producto.codigo, 'nombre': pe.producto.nombre, 'stock': cantidad_json(pe.stock), 'unidad_medida': pe.producto.unidad_medida}
        for pe in qs.order_by('producto__nombre')[:15]
    ]})


@login_required
@role_required(*ROLES_CONCILIAR)
@requiere_modulo('inventario')
@require_POST
def kardex_conciliar(request):
    """Registra "saldo inicial / conciliación" para que el historial coincida
    con el inventario real. Solo INSERTA movimientos; no cambia stock ni
    modifica el historial existente."""
    p = _parametros(request)
    if request.user.rol_en(p['empresa']) not in ROLES_CONCILIAR:
        raise Http404
    if request.POST.get('todos'):
        hechos = kx.conciliar_empresa(p['empresa'], request.user, aplicar=True)
        messages.success(request, f'Kardex conciliado: {len(hechos)} producto(s) regularizado(s).'
                         if hechos else 'No hay productos con descuadre: el Kardex ya coincide con el inventario.')
    elif p['pe']:
        mov = kx.conciliar_producto(p['empresa'], p['pe'].producto, request.user)
        messages.success(request, 'Se registró el movimiento de conciliación; el Kardex ya coincide con el inventario real.'
                         if mov else 'Este producto ya está cuadrado con el inventario real.')
    destino = redirect('inventory:kardex')
    if p['pe']:
        destino['Location'] += f'?sucursal={p["empresa"].pk}&producto={p["pe"].producto_id}'
    return destino


# ---------------------------------------------------------------------------
# Exportación
# ---------------------------------------------------------------------------

def _periodo_texto(p):
    d = p['desde'].strftime('%d/%m/%Y') if p['desde'] else 'inicio'
    h = p['hasta'].strftime('%d/%m/%Y') if p['hasta'] else timezone.localdate().strftime('%d/%m/%Y')
    return f'{d} a {h}'


def _num(v, dec=2):
    s = f'{Decimal(v):,.{dec}f}'
    return s.replace(',', '#').replace('.', ',').replace('#', '.')


@login_required
@role_required(*ROLES_KARDEX)
@requiere_modulo('inventario')
@require_GET
def kardex_exportar(request, formato):
    if formato not in ('xlsx', 'pdf'):
        raise Http404
    p = _parametros(request)
    if p['pe']:
        res = kx.construir(p['empresa'], p['pe'].producto, desde=p['desde'], hasta=p['hasta'],
                           bodega=p['bodega'], tipo=p['tipo'] or None)
        conc = kx.conciliacion(p['empresa'], p['pe'].producto, p['pe'])
        return (_xlsx_kardex if formato == 'xlsx' else _pdf_kardex)(p, res, conc)
    return (_xlsx_resumen if formato == 'xlsx' else _pdf_resumen)(p, _resumen_qs(p))


def _nombre_archivo(prefijo, p):
    base = p['pe'].producto.codigo if p['pe'] else 'existencias'
    limpio = ''.join(c if c.isalnum() or c in '-_' else '_' for c in str(base))
    return f'{prefijo}_{limpio}_{timezone.localdate():%Y%m%d}'


def _cabecera(p, conc=None):
    lineas = [f'Empresa / sucursal: {p["empresa"].nombre_comercial}']
    if p['pe']:
        lineas.append(f'Producto: {p["pe"].producto.codigo} - {p["pe"].producto.nombre}')
    lineas.append(f'Período: {_periodo_texto(p)}')
    lineas.append(f'Bodega: {p["bodega"].nombre if p["bodega"] else "Todas"}'
                  + (f' · Tipo: {kx.TIPOS_DICT[p["tipo"]]}' if p['tipo'] else ''))
    return lineas


def _xlsx_kardex(p, res, conc):
    from django.http import HttpResponse
    from openpyxl import Workbook
    from openpyxl.styles import Font
    from openpyxl.utils import get_column_letter

    libro = Workbook()
    h = libro.active
    h.title = 'Kardex'
    h.append(['KARDEX DE INVENTARIO'])
    h['A1'].font = Font(bold=True, size=14)
    for linea in _cabecera(p, conc):
        h.append([linea])
    h.append([f'Generado: {timezone.localtime():%d/%m/%Y %H:%M}'])
    h.append([])
    enc = ['Fecha', 'Documento', 'Tipo', 'Detalle', 'Bodega', 'Entradas (u)', 'Salidas (u)', 'Costo unitario',
           'Valor entradas', 'Valor salidas', 'Costo promedio', 'Saldo (u)', 'Saldo valorizado', 'Usuario']
    h.append(enc)
    fila_enc = h.max_row
    for c in h[fila_enc]:
        c.font = Font(bold=True)
    h.append(['Saldo de apertura', '', '', '', '', '', '', '', '', '', float(res.apertura_costo),
              res.apertura_unidades, float(res.apertura_valor)])
    for f in res.filas:
        h.append([timezone.localtime(f.fecha).strftime('%d/%m/%Y %H:%M'), f.documento, f.tipo_label, f.detalle,
                  f.bodega, f.entrada or None, f.salida or None, float(f.costo_unitario),
                  float(f.valor_entrada) or None, float(f.valor_salida) or None, float(f.costo_promedio),
                  f.saldo_unidades, float(f.saldo_valor), f.usuario])
    h.append(['TOTALES / CIERRE', '', '', '', '', res.total_entradas, res.total_salidas, '',
              float(res.valor_entradas), float(res.valor_salidas), float(res.cierre_costo),
              res.cierre_unidades, float(res.cierre_valor)])
    for c in h[h.max_row]:
        c.font = Font(bold=True)
    h.append([])
    h.append(['Conciliación con inventario real',
              f'Unidades kardex {conc["unidades_kardex"]} / real {conc["unidades_real"]}',
              f'Valor kardex {_num(conc["valor_kardex"])} / real {_num(conc["valor_real"])}',
              'CUADRADO' if conc['cuadrado'] else 'DESCUADRE: revisar'])
    for fila in h.iter_rows(min_row=fila_enc + 1, max_row=h.max_row):
        for i in (7, 8, 9, 10, 11, 13):
            fila[i].number_format = '#,##0.00'
    for i, ancho in enumerate([17, 22, 14, 40, 16, 12, 12, 14, 15, 15, 15, 11, 17, 18], start=1):
        h.column_dimensions[get_column_letter(i)].width = ancho
    h.freeze_panes = h.cell(row=fila_enc + 1, column=1)
    r = HttpResponse(content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    r['Content-Disposition'] = f'attachment; filename="{_nombre_archivo("kardex", p)}.xlsx"'
    libro.save(r)
    return r


def _pdf_kardex(p, res, conc):
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import landscape, letter
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.lib.units import cm
    from reportlab.platypus import Paragraph, Spacer, Table, TableStyle

    from core.pdf import crear_documento_pdf, respuesta_pdf

    estilos = getSampleStyleSheet()
    chico = estilos['Normal'].clone('chico', fontSize=7, leading=8.5)
    buffer, doc = crear_documento_pdf(
        pagesize=landscape(letter), leftMargin=1 * cm, rightMargin=1 * cm, topMargin=1 * cm, bottomMargin=1 * cm,
        title='Kardex de inventario')
    flow = [Paragraph('Kardex de inventario', estilos['Title'])]
    flow += [Paragraph(l, estilos['Normal']) for l in _cabecera(p, conc)]
    flow.append(Spacer(1, 6))
    datos = [['Fecha', 'Documento', 'Tipo', 'Entradas', 'Salidas', 'Costo unit.', 'Costo prom.', 'Saldo (u)',
              'Saldo valorizado']]
    datos.append([Paragraph('<b>Saldo de apertura</b>', chico), '', '', '', '', '', _num(res.apertura_costo),
                  str(res.apertura_unidades), _num(res.apertura_valor)])
    for f in res.filas:
        datos.append([timezone.localtime(f.fecha).strftime('%d/%m/%Y %H:%M'),
                      Paragraph((f.documento or '—')[:60], chico), f.tipo_label, f.entrada or '', f.salida or '',
                      _num(f.costo_unitario), _num(f.costo_promedio), str(f.saldo_unidades), _num(f.saldo_valor)])
    datos.append([Paragraph('<b>Totales / cierre</b>', chico), '', '', res.total_entradas, res.total_salidas, '',
                  _num(res.cierre_costo), str(res.cierre_unidades), _num(res.cierre_valor)])
    t = Table(datos, repeatRows=1, colWidths=[3 * cm, 6.2 * cm, 2.8 * cm, 2 * cm, 2 * cm, 2.6 * cm, 2.6 * cm, 2.1 * cm, 3.3 * cm])
    t.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#1f2937')), ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
        ('FONTSIZE', (0, 0), (-1, -1), 7), ('ALIGN', (3, 0), (-1, -1), 'RIGHT'),
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('ROWBACKGROUNDS', (0, 1), (-1, -2), [colors.white, colors.HexColor('#f3f4f6')]),
        ('FONTNAME', (0, -1), (-1, -1), 'Helvetica-Bold'), ('LINEABOVE', (0, -1), (-1, -1), 0.8, colors.black),
        ('GRID', (0, 0), (-1, -1), 0.25, colors.HexColor('#d1d5db')),
    ]))
    flow.append(t)
    flow.append(Spacer(1, 6))
    flow.append(Paragraph(
        f'<b>Conciliación:</b> unidades kardex {conc["unidades_kardex"]} / inventario real {conc["unidades_real"]} · '
        f'valor kardex $ {_num(conc["valor_kardex"])} / real $ {_num(conc["valor_real"])} · '
        + ('CUADRADO' if conc['cuadrado'] else '<b>DESCUADRE: revisar</b>'), estilos['Normal']))
    doc.build(flow)
    return respuesta_pdf(buffer, _nombre_archivo('kardex', p))


_ESTADO_TXT = dict(ESTADOS)


def _xlsx_resumen(p, filas):
    from django.http import HttpResponse
    from openpyxl import Workbook
    from openpyxl.styles import Font
    from openpyxl.utils import get_column_letter

    libro = Workbook()
    h = libro.active
    h.title = 'Existencias valorizadas'
    h.append(['EXISTENCIAS VALORIZADAS (Kardex)'])
    h['A1'].font = Font(bold=True, size=14)
    h.append([f'Empresa / sucursal: {p["empresa"].nombre_comercial}'])
    h.append([f'Generado: {timezone.localtime():%d/%m/%Y %H:%M}'])
    h.append([])
    h.append(['Código', 'Producto', 'Stock real', 'Costo promedio', 'Valor inventario', 'Movimientos', 'Estado Kardex'])
    for c in h[h.max_row]:
        c.font = Font(bold=True)
    for f in filas:
        h.append([f.producto.codigo, f.producto.nombre, f.stock, float(f.costo_promedio or 0), float(f.valor),
                  f.n_mov or 0, _ESTADO_TXT[f.estado_kardex]])
    h.append(['TOTAL', '', sum(f.stock for f in filas), '', float(sum((f.valor for f in filas), Decimal('0')))])
    for c in h[h.max_row]:
        c.font = Font(bold=True)
    for fila in h.iter_rows(min_row=6, max_row=h.max_row):
        fila[3].number_format = fila[4].number_format = '#,##0.00'
    for i, ancho in enumerate([16, 44, 11, 15, 17, 13, 18], start=1):
        h.column_dimensions[get_column_letter(i)].width = ancho
    r = HttpResponse(content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    r['Content-Disposition'] = f'attachment; filename="{_nombre_archivo("kardex", p)}.xlsx"'
    libro.save(r)
    return r


def _pdf_resumen(p, filas):
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import letter
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.lib.units import cm
    from reportlab.platypus import Paragraph, Spacer, Table, TableStyle

    from core.pdf import crear_documento_pdf, respuesta_pdf

    estilos = getSampleStyleSheet()
    chico = estilos['Normal'].clone('chico2', fontSize=7, leading=8.5)
    buffer, doc = crear_documento_pdf(pagesize=letter, leftMargin=1.2 * cm, rightMargin=1.2 * cm,
                                      topMargin=1.2 * cm, bottomMargin=1.2 * cm, title='Existencias valorizadas')
    flow = [Paragraph('Existencias valorizadas (Kardex)', estilos['Title']),
            Paragraph(f'Empresa / sucursal: {p["empresa"].nombre_comercial} · '
                      f'{timezone.localtime():%d/%m/%Y %H:%M}', estilos['Normal']), Spacer(1, 6)]
    datos = [['Código', 'Producto', 'Stock', 'Costo prom.', 'Valor', 'Estado']]
    for f in filas:
        datos.append([f.producto.codigo, Paragraph(f.producto.nombre[:70], chico), f.stock,
                      _num(f.costo_promedio or 0), _num(f.valor), _ESTADO_TXT[f.estado_kardex]])
    datos.append(['TOTAL', '', sum(f.stock for f in filas), '', _num(sum((f.valor for f in filas), Decimal('0'))), ''])
    t = Table(datos, repeatRows=1, colWidths=[2.4 * cm, 7 * cm, 1.8 * cm, 2.6 * cm, 3 * cm, 2.4 * cm])
    t.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#1f2937')), ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
        ('FONTSIZE', (0, 0), (-1, -1), 7), ('ALIGN', (2, 0), (4, -1), 'RIGHT'),
        ('FONTNAME', (0, -1), (-1, -1), 'Helvetica-Bold'),
        ('GRID', (0, 0), (-1, -1), 0.25, colors.HexColor('#d1d5db')),
    ]))
    flow.append(t)
    doc.build(flow)
    return respuesta_pdf(buffer, _nombre_archivo('kardex', p))

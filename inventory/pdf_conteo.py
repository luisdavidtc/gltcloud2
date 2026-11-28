"""PDF del conteo físico (reportlab, plomería común en core.pdf). Si el conteo
está abierto es una hoja de conteo (todas las líneas, contado en blanco);
si está cerrado, el resultado con diferencias y su cuenta destino."""

from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import cm
from reportlab.platypus import Paragraph, Spacer, Table, TableStyle

from core.pdf import crear_documento_pdf, respuesta_pdf

from .models import ConteoFisico


def _pesos(valor):
    return f'$ {valor:,.0f}'.replace(',', '.')


def pdf_conteo(conteo):
    estilos = getSampleStyleSheet()
    buffer, doc = crear_documento_pdf(
        pagesize=letter, leftMargin=1.5 * cm, rightMargin=1.5 * cm, topMargin=1.5 * cm, bottomMargin=1.5 * cm,
        title=f'Conteo físico #{conteo.pk}',
    )
    abierto = conteo.estado == ConteoFisico.Estado.ABIERTO
    lineas = list(conteo.lineas.select_related('producto'))
    if not abierto:
        lineas = [l for l in lineas if l.cantidad_contada is not None]

    cierre = conteo.fecha_cierre.strftime('%d/%m/%Y %H:%M') if conteo.fecha_cierre else '—'
    flow = [
        Paragraph(f'Conteo físico de inventario #{conteo.pk}', estilos['Title']),
        Paragraph(
            f'<b>Empresa:</b> {conteo.empresa.nombre_comercial} &nbsp; <b>Alcance:</b> {conteo.descripcion_alcance} '
            f'&nbsp; <b>Estado:</b> {conteo.get_estado_display()}', estilos['Normal']),
        Paragraph(
            f'<b>Inicio:</b> {conteo.fecha_inicio:%d/%m/%Y %H:%M} por {conteo.creado_por} &nbsp; '
            f'<b>Cierre:</b> {cierre}'
            + (f' por {conteo.resuelto_por}' if conteo.resuelto_por_id else ''), estilos['Normal']),
        Spacer(1, 0.4 * cm),
    ]

    if abierto:
        filas = [['Código', 'Producto', 'Sistema', 'Contado']]
        filas += [[l.producto.codigo, l.producto.nombre[:45], l.stock_sistema, '________'] for l in lineas]
        anchos = [3 * cm, 9 * cm, 2.5 * cm, 3 * cm]
    else:
        filas = [['Código', 'Producto', 'Sistema', 'Contado', 'Dif.', 'Valor', 'Cuenta']]
        for l in lineas:
            if conteo.estado == ConteoFisico.Estado.APROBADO:
                dif, valor, cuenta = l.diferencia, _pesos(l.valor_diferencia), l.cuenta_destino
            else:
                dif, valor, cuenta = l.diferencia_actual, '', ''
            filas.append([l.producto.codigo, l.producto.nombre[:32], l.stock_sistema,
                          l.cantidad_contada, dif, valor, cuenta[:24]])
        anchos = [2.2 * cm, 5 * cm, 1.6 * cm, 1.6 * cm, 1.3 * cm, 2.4 * cm, 4 * cm]
    tabla = Table(filas, colWidths=anchos, repeatRows=1)
    tabla.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#0F2F3A')),
        ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
        ('FONTSIZE', (0, 0), (-1, -1), 8),
        ('GRID', (0, 0), (-1, -1), 0.25, colors.lightgrey),
        ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, colors.HexColor('#F6F8FA')]),
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
    ]))
    flow.append(tabla)

    if conteo.estado == ConteoFisico.Estado.APROBADO:
        faltante = -sum(l.valor_diferencia for l in lineas if l.valor_diferencia < 0)
        sobrante = sum(l.valor_diferencia for l in lineas if l.valor_diferencia > 0)
        no_contados = conteo.lineas.filter(cantidad_contada__isnull=True).count()
        flow += [
            Spacer(1, 0.4 * cm),
            Paragraph(f'<b>Pérdida de inventario (faltantes):</b> {_pesos(faltante)} &nbsp; '
                      f'<b>Sobrante de inventario:</b> {_pesos(sobrante)}', estilos['Normal']),
            Paragraph(f'Productos no contados (sin cambios): {no_contados}. Valores a costo promedio.',
                      estilos['Normal']),
        ]
    doc.build(flow)
    return respuesta_pdf(buffer, f'conteo-fisico-{conteo.pk}')

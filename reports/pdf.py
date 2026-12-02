"""
Exportación a PDF del módulo de Reportes.

Un único constructor genérico (`generar_pdf_reporte`) sirve a los 9
reportes: encabezado con logo y datos de la empresa (igual estilo que
`cashregister/pdf.py`), bloque de filtros aplicados, tabla de
resumen/KPIs opcional y la tabla principal de datos. Cada vista de
`views.py` solo arma sus columnas/filas/resumen ya formateados como
texto y llama a esta función, en vez de repetir la plomería de
reportlab en cada reporte.
"""

from io import BytesIO

from reportlab.lib import colors
from reportlab.lib.pagesizes import letter, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Image, Paragraph, Spacer, Table, TableStyle

from django.utils import timezone

from core.pdf import crear_documento_pdf, respuesta_pdf

COLOR_PRIMARIO = colors.HexColor('#2563eb')
COLOR_MUTED = colors.HexColor('#6b7280')
COLOR_ENCABEZADO_TABLA = colors.HexColor('#f3f4f6')
COLOR_LINEA = colors.HexColor('#d1d5db')


def generar_pdf_reporte(
    titulo, config, columnas, filas, nombre_archivo,
    subtitulo=None, filtros_aplicados=None, resumen=None,
    ancho_columnas=None, alinear_derecha=None, apaisado=False,
    nota=None,
):
    """Construye y devuelve el PDF descargable de un reporte.

    - titulo: título del reporte (ej. "Ventas del día").
    - config: dict de `company.utils.obtener_configuracion_empresa()`.
    - columnas: lista de encabezados de la tabla principal.
    - filas: lista de listas, ya formateadas como texto/strings.
    - nombre_archivo: nombre sin extensión para la descarga.
    - subtitulo: texto opcional bajo el título (ej. rango de fechas).
    - filtros_aplicados: lista de strings "Etiqueta: valor" con los
      filtros activos, se muestra como una línea de referencia.
    - resumen: lista de pares [etiqueta, valor] para una tabla de
      KPIs/totales antes de la tabla principal.
    - ancho_columnas: lista de anchos (en puntos) para la tabla
      principal; si no se indica, reportlab reparte el espacio.
    - alinear_derecha: lista de índices de columna a alinear a la
      derecha (para valores numéricos/monetarios).
    - apaisado: usa tamaño carta horizontal (para tablas con muchas
      columnas, ej. Reparaciones o Caja).
    - nota: texto aclaratorio opcional al final del documento (ej.
      "El módulo de Compras aún no está implementado").
    """
    empresa = config['empresa']
    branding = config['branding']
    pagesize = landscape(letter) if apaisado else letter

    buffer, documento = crear_documento_pdf(
        pagesize=pagesize,
        leftMargin=16 * mm, rightMargin=16 * mm, topMargin=14 * mm, bottomMargin=14 * mm,
    )

    estilos = getSampleStyleSheet()
    estilo_empresa = ParagraphStyle('Empresa', parent=estilos['Heading2'], fontSize=13, textColor=COLOR_PRIMARIO)
    estilo_subempresa = ParagraphStyle('SubEmpresa', parent=estilos['Normal'], fontSize=8.5, textColor=COLOR_MUTED)
    estilo_titulo = ParagraphStyle('TituloReporte', parent=estilos['Heading1'], fontSize=15, spaceBefore=8, spaceAfter=2)
    estilo_subtitulo = ParagraphStyle('Subtitulo', parent=estilos['Normal'], fontSize=9.5, textColor=COLOR_MUTED)
    estilo_filtros = ParagraphStyle('Filtros', parent=estilos['Normal'], fontSize=8.5, textColor=COLOR_MUTED, spaceBefore=4)
    estilo_seccion = ParagraphStyle('Seccion', parent=estilos['Heading3'], fontSize=11, spaceBefore=12, spaceAfter=6)
    estilo_nota = ParagraphStyle('Nota', parent=estilos['Normal'], fontSize=8.5, textColor=COLOR_MUTED, spaceBefore=10)

    flowables = []

    if branding and branding.logo_principal:
        try:
            with branding.logo_principal.open('rb') as archivo:
                imagen_logo = BytesIO(archivo.read())
            flowables.append(Image(imagen_logo, width=32 * mm, height=32 * mm, kind='proportional'))
            flowables.append(Spacer(1, 4))
        except (FileNotFoundError, ValueError):
            pass

    flowables.append(Paragraph(empresa.nombre_comercial or 'Mi Empresa', estilo_empresa))
    datos_empresa = [p for p in (empresa.razon_social, f'NIT {empresa.nit}' if empresa.nit else '') if p]
    if datos_empresa:
        flowables.append(Paragraph(' · '.join(datos_empresa), estilo_subempresa))

    flowables.append(Paragraph(titulo, estilo_titulo))
    if subtitulo:
        flowables.append(Paragraph(subtitulo, estilo_subtitulo))
    if filtros_aplicados:
        flowables.append(Paragraph('Filtros: ' + ' · '.join(filtros_aplicados), estilo_filtros))

    if resumen:
        flowables.append(Paragraph('Resumen', estilo_seccion))
        tabla_resumen = Table(resumen, colWidths=[220, 200])
        tabla_resumen.setStyle(TableStyle([
            ('FONTSIZE', (0, 0), (-1, -1), 9.5),
            ('ALIGN', (1, 0), (1, -1), 'RIGHT'),
            ('FONTNAME', (0, 0), (0, -1), 'Helvetica-Bold'),
            ('LINEBELOW', (0, 0), (-1, -1), 0.4, COLOR_LINEA),
            ('TOPPADDING', (0, 0), (-1, -1), 3.5),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 3.5),
        ]))
        flowables.append(tabla_resumen)

    flowables.append(Paragraph('Detalle', estilo_seccion))
    if filas:
        estilo_tabla = [
            ('FONTSIZE', (0, 0), (-1, -1), 8),
            ('BACKGROUND', (0, 0), (-1, 0), COLOR_ENCABEZADO_TABLA),
            ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
            ('LINEBELOW', (0, 0), (-1, 0), 0.6, COLOR_LINEA),
            ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, colors.HexColor('#fafafa')]),
            ('TOPPADDING', (0, 0), (-1, -1), 3),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 3),
            ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ]
        for indice in (alinear_derecha or []):
            estilo_tabla.append(('ALIGN', (indice, 0), (indice, -1), 'RIGHT'))
        tabla = Table([columnas] + list(filas), colWidths=ancho_columnas, repeatRows=1)
        tabla.setStyle(TableStyle(estilo_tabla))
        flowables.append(tabla)
    else:
        flowables.append(Paragraph('No hay datos para los filtros seleccionados.', estilos['Normal']))

    if nota:
        flowables.append(Paragraph(nota, estilo_nota))

    flowables.append(Spacer(1, 10))
    flowables.append(Paragraph(
        f'Generado el {timezone.localtime():%d/%m/%Y %H:%M} · Módulo de Reportes.',
        ParagraphStyle('Pie', parent=estilos['Normal'], fontSize=7.5, textColor=COLOR_MUTED),
    ))

    documento.build(flowables)
    return respuesta_pdf(buffer, nombre_archivo)

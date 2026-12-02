"""
Exportación del cierre de caja a PDF.

Reutiliza la plomería genérica de `core.pdf` (crear el documento,
devolver la respuesta HTTP) en vez de duplicarla: este módulo solo
arma los 'flowables' propios del reporte de cierre (logo, datos de la
empresa, tablas de ventas por método de pago, gastos, otros ingresos
y saldo final).
"""

from io import BytesIO

from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.units import mm
from reportlab.platypus import Image, Paragraph, Spacer, Table, TableStyle
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle

from core.pdf import crear_documento_pdf, respuesta_pdf

COLOR_PRIMARIO = colors.HexColor('#2563eb')
COLOR_MUTED = colors.HexColor('#6b7280')


def _moneda(simbolo, valor):
    return f'{simbolo}{valor:,.0f}'.replace(',', '.')


def generar_pdf_cierre(datos, config):
    """Construye el PDF de cierre de caja a partir de los datos ya
    calculados por `services.generar_datos_cierre` y la configuración
    de empresa (`company.utils.obtener_configuracion_empresa`).

    Devuelve un HttpResponse descargable (ver `core.pdf.respuesta_pdf`).
    """
    sesion = datos['sesion']
    empresa = config['empresa']
    branding = config['branding']
    simbolo = empresa.simbolo_moneda or '$'

    buffer, documento = crear_documento_pdf(
        pagesize=letter,
        leftMargin=18 * mm, rightMargin=18 * mm, topMargin=16 * mm, bottomMargin=16 * mm,
    )

    estilos = getSampleStyleSheet()
    estilo_titulo = ParagraphStyle(
        'TituloCierre', parent=estilos['Heading1'], fontSize=16, textColor=COLOR_PRIMARIO, spaceAfter=2,
    )
    estilo_subtitulo = ParagraphStyle(
        'SubtituloCierre', parent=estilos['Normal'], fontSize=10, textColor=COLOR_MUTED,
    )
    estilo_seccion = ParagraphStyle(
        'SeccionCierre', parent=estilos['Heading3'], fontSize=11.5, spaceBefore=14, spaceAfter=6,
    )

    flowables = []

    # ---- Encabezado: logo + datos de la empresa ----
    if branding and branding.logo_principal:
        try:
            with branding.logo_principal.open('rb') as archivo:
                imagen_logo = BytesIO(archivo.read())
            logo = Image(imagen_logo, width=42 * mm, height=42 * mm, kind='proportional')
            flowables.append(logo)
            flowables.append(Spacer(1, 4))
        except (FileNotFoundError, ValueError):
            pass

    flowables.append(Paragraph(empresa.nombre_comercial or 'Mi Empresa', estilo_titulo))
    datos_empresa = []
    if empresa.razon_social:
        datos_empresa.append(empresa.razon_social)
    if empresa.nit:
        datos_empresa.append(f'NIT {empresa.nit}')
    if empresa.direccion:
        datos_empresa.append(empresa.direccion)
    if empresa.telefono:
        datos_empresa.append(f'Tel {empresa.telefono}')
    if datos_empresa:
        flowables.append(Paragraph(' · '.join(datos_empresa), estilo_subtitulo))

    flowables.append(Spacer(1, 10))
    flowables.append(Paragraph(f'Cierre de Caja — {sesion.numero}', estilo_seccion))

    encabezado_datos = [
        ['Responsable', sesion.usuario.get_full_name() or sesion.usuario.username],
        ['Apertura', sesion.fecha_apertura.strftime('%d/%m/%Y %H:%M')],
        ['Cierre', sesion.fecha_cierre.strftime('%d/%m/%Y %H:%M') if sesion.fecha_cierre else '—'],
        ['Estado', sesion.get_estado_display()],
    ]
    if sesion.caja_id:
        encabezado_datos.insert(0, ['Caja', sesion.caja.nombre])
    tabla_encabezado = Table(encabezado_datos, colWidths=[100, 320])
    tabla_encabezado.setStyle(TableStyle([
        ('FONTNAME', (0, 0), (0, -1), 'Helvetica-Bold'),
        ('FONTSIZE', (0, 0), (-1, -1), 9.5),
        ('TEXTCOLOR', (0, 0), (0, -1), COLOR_MUTED),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 3),
        ('TOPPADDING', (0, 0), (-1, -1), 3),
    ]))
    flowables.append(tabla_encabezado)

    # ---- Resumen de saldo ----
    flowables.append(Paragraph('Resumen de saldo', estilo_seccion))
    resumen_filas = [
        ['Saldo inicial', _moneda(simbolo, datos['saldo_inicial'])],
        ['Total ingresos', _moneda(simbolo, datos['total_ingresos_caja'])],
        ['Total egresos', _moneda(simbolo, datos['total_egresos_caja'])],
        ['Saldo final', _moneda(simbolo, datos['saldo_final'])],
    ]
    resumen_filas.append(['Fecha de operación', sesion.business_date.strftime('%d/%m/%Y')])
    if sesion.efectivo_esperado is not None:
        resumen_filas.append(['Efectivo esperado', _moneda(simbolo, sesion.efectivo_esperado)])
    if sesion.efectivo_contado is not None:
        resumen_filas.extend([
            ['Efectivo contado', _moneda(simbolo, sesion.efectivo_contado)],
            ['Diferencia', _moneda(simbolo, sesion.diferencia)],
        ])
    else:
        resumen_filas.append(['Arqueo físico', 'PENDIENTE de verificación (cierre automático)' if sesion.arqueo_pendiente else 'Sin conteo físico registrado'])
    if sesion.cierre_automatico:
        resumen_filas.append(['Motivo', sesion.motivo_cierre or 'Cierre automático diario'])
    for valor, cantidad in sesion.cierre_denominaciones.items():
        resumen_filas.append([f'Denominación ${int(valor):,}'.replace(',', '.'), str(cantidad)])
    tabla_resumen = Table(resumen_filas, colWidths=[220, 200])
    tabla_resumen.setStyle(TableStyle([
        ('FONTSIZE', (0, 0), (-1, -1), 10),
        ('ALIGN', (1, 0), (1, -1), 'RIGHT'),
        ('LINEBELOW', (0, 0), (-1, -2), 0.5, colors.HexColor('#e5e7eb')),
        ('FONTNAME', (0, -1), (-1, -1), 'Helvetica-Bold'),
        ('LINEABOVE', (0, -1), (-1, -1), 1, COLOR_PRIMARIO),
        ('TOPPADDING', (0, 0), (-1, -1), 4),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
    ]))
    flowables.append(tabla_resumen)

    # ---- Ventas por método de pago ----
    flowables.append(Paragraph('Ventas por método de pago', estilo_seccion))
    if datos['ventas_por_metodo']:
        filas_metodo = [['Método de pago', 'Cantidad', 'Total']]
        for fila in datos['ventas_por_metodo']:
            filas_metodo.append([
                fila['metodo_pago_display'], str(fila['cantidad']), _moneda(simbolo, fila['total']),
            ])
        filas_metodo.append(['Total ventas', '', _moneda(simbolo, datos['total_ventas'])])
        tabla_metodos = Table(filas_metodo, colWidths=[220, 100, 100])
        tabla_metodos.setStyle(TableStyle([
            ('FONTSIZE', (0, 0), (-1, -1), 9.5),
            ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#f3f4f6')),
            ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
            ('FONTNAME', (0, -1), (-1, -1), 'Helvetica-Bold'),
            ('ALIGN', (1, 0), (-1, -1), 'RIGHT'),
            ('LINEBELOW', (0, 0), (-1, 0), 0.5, colors.HexColor('#d1d5db')),
            ('LINEABOVE', (0, -1), (-1, -1), 1, COLOR_PRIMARIO),
            ('TOPPADDING', (0, 0), (-1, -1), 4),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
        ]))
        flowables.append(tabla_metodos)
    else:
        flowables.append(Paragraph('No se registraron ventas en esta sesión.', estilos['Normal']))

    # ---- Gastos ----
    flowables.append(Paragraph('Gastos', estilo_seccion))
    if datos['gastos']:
        filas_gastos = [['Fecha', 'Concepto', 'Valor']]
        for gasto in datos['gastos']:
            filas_gastos.append([
                gasto.fecha_hora.strftime('%d/%m %H:%M'), gasto.concepto, _moneda(simbolo, gasto.valor),
            ])
        filas_gastos.append(['', 'Total gastos', _moneda(simbolo, datos['total_gastos'])])
        tabla_gastos = Table(filas_gastos, colWidths=[80, 260, 80])
        tabla_gastos.setStyle(TableStyle([
            ('FONTSIZE', (0, 0), (-1, -1), 9.5),
            ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#f3f4f6')),
            ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
            ('FONTNAME', (0, -1), (-1, -1), 'Helvetica-Bold'),
            ('ALIGN', (2, 0), (2, -1), 'RIGHT'),
            ('LINEBELOW', (0, 0), (-1, 0), 0.5, colors.HexColor('#d1d5db')),
            ('LINEABOVE', (0, -1), (-1, -1), 1, COLOR_PRIMARIO),
            ('TOPPADDING', (0, 0), (-1, -1), 4),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
        ]))
        flowables.append(tabla_gastos)
    else:
        flowables.append(Paragraph('No se registraron gastos en esta sesión.', estilos['Normal']))

    # ---- Otros ingresos ----
    flowables.append(Paragraph('Otros ingresos', estilo_seccion))
    if datos['otros_ingresos']:
        filas_ingresos = [['Fecha', 'Concepto', 'Valor']]
        for ingreso in datos['otros_ingresos']:
            filas_ingresos.append([
                ingreso.fecha_hora.strftime('%d/%m %H:%M'), ingreso.concepto, _moneda(simbolo, ingreso.valor),
            ])
        filas_ingresos.append(['', 'Total otros ingresos', _moneda(simbolo, datos['total_otros_ingresos'])])
        tabla_ingresos = Table(filas_ingresos, colWidths=[80, 260, 80])
        tabla_ingresos.setStyle(TableStyle([
            ('FONTSIZE', (0, 0), (-1, -1), 9.5),
            ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#f3f4f6')),
            ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
            ('FONTNAME', (0, -1), (-1, -1), 'Helvetica-Bold'),
            ('ALIGN', (2, 0), (2, -1), 'RIGHT'),
            ('LINEBELOW', (0, 0), (-1, 0), 0.5, colors.HexColor('#d1d5db')),
            ('LINEABOVE', (0, -1), (-1, -1), 1, COLOR_PRIMARIO),
            ('TOPPADDING', (0, 0), (-1, -1), 4),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
        ]))
        flowables.append(tabla_ingresos)
    else:
        flowables.append(Paragraph('No se registraron otros ingresos en esta sesión.', estilos['Normal']))

    if datos['movimientos_tesoreria']:
        flowables.append(Paragraph('Movimientos en tesorería', estilo_seccion))
        filas = [['Fecha', 'Método', 'Tipo', 'Valor']]
        filas.extend([
            movimiento.fecha.strftime('%d/%m/%Y'), movimiento.metodo.nombre,
            movimiento.get_tipo_display(), _moneda(simbolo, movimiento.valor),
        ] for movimiento in datos['movimientos_tesoreria'])
        flowables.append(Table(filas, colWidths=[85, 165, 75, 95], repeatRows=1))

    # ---- Listado de ventas ----
    flowables.append(Paragraph('Listado de ventas', estilo_seccion))
    if datos['ventas']:
        filas_ventas = [['N.º', 'Hora', 'Cliente', 'Pago', 'Total']]
        for venta in datos['ventas']:
            filas_ventas.append([
                venta.numero,
                venta.fecha.strftime('%H:%M'),
                venta.cliente.nombre_completo,
                venta.forma_pago_display,
                _moneda(simbolo, venta.total),
            ])
        tabla_ventas = Table(filas_ventas, colWidths=[60, 50, 160, 90, 60], repeatRows=1)
        tabla_ventas.setStyle(TableStyle([
            ('FONTSIZE', (0, 0), (-1, -1), 8.5),
            ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#f3f4f6')),
            ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
            ('ALIGN', (4, 0), (4, -1), 'RIGHT'),
            ('LINEBELOW', (0, 0), (-1, 0), 0.5, colors.HexColor('#d1d5db')),
            ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, colors.HexColor('#fafafa')]),
            ('TOPPADDING', (0, 0), (-1, -1), 3),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 3),
        ]))
        flowables.append(tabla_ventas)
    else:
        flowables.append(Paragraph('No se registraron ventas en esta sesión.', estilos['Normal']))

    flowables.append(Spacer(1, 14))
    flowables.append(Paragraph(
        f'Documento generado automáticamente al cierre de la caja {sesion.numero}.',
        ParagraphStyle('Pie', parent=estilos['Normal'], fontSize=8, textColor=COLOR_MUTED),
    ))

    documento.build(flowables)
    return respuesta_pdf(buffer, f'cierre_caja_{sesion.numero}')

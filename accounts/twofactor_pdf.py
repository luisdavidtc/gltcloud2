"""
PDF descargable con los 10 códigos de recuperación del 2FA.

Reutiliza `core.pdf` (mismo criterio que `cashregister/pdf.py` o
`reports/pdf.py`): este módulo solo arma los 'flowables' propios.
"""

from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, Spacer, Table, TableStyle

from core.pdf import crear_documento_pdf, respuesta_pdf

COLOR_PRIMARIO = colors.HexColor('#0FB9B1')
COLOR_MUTED = colors.HexColor('#6b7280')
COLOR_ALERTA = colors.HexColor('#dc2626')


def generar_pdf_codigos_recuperacion(usuario, codigos_planos, nombre_empresa=''):
    """`codigos_planos`: lista de 10 strings en texto plano (solo
    existen en memoria en el momento de la activación — ver
    `accounts.views_totp.activar_2fa` — nunca se guardan así en la
    base de datos). Devuelve un HttpResponse descargable."""
    buffer, documento = crear_documento_pdf(
        pagesize=letter,
        leftMargin=20 * mm, rightMargin=20 * mm, topMargin=18 * mm, bottomMargin=18 * mm,
    )

    estilos = getSampleStyleSheet()
    estilo_titulo = ParagraphStyle(
        'TituloCodigos', parent=estilos['Heading1'], fontSize=16, textColor=COLOR_PRIMARIO, spaceAfter=4,
    )
    estilo_subtitulo = ParagraphStyle(
        'SubtituloCodigos', parent=estilos['Normal'], fontSize=10, textColor=COLOR_MUTED, spaceAfter=10,
    )
    estilo_alerta = ParagraphStyle(
        'AlertaCodigos', parent=estilos['Normal'], fontSize=9.5, textColor=COLOR_ALERTA, spaceBefore=12,
    )

    prefijo_empresa = f'{nombre_empresa} · ' if nombre_empresa else ''
    linea_generado = ''
    if usuario.two_factor_confirmed_at:
        linea_generado = f' · Generados: {usuario.two_factor_confirmed_at:%Y-%m-%d %H:%M}'
    subtitulo = f'{prefijo_empresa}Usuario: {usuario.username}{linea_generado}'

    flowables = [
        Paragraph('Códigos de recuperación', estilo_titulo),
        Paragraph(subtitulo, estilo_subtitulo),
        Spacer(1, 6),
    ]

    filas = [[codigo] for codigo in codigos_planos]
    tabla = Table(filas, colWidths=[80 * mm])
    tabla.setStyle(TableStyle([
        ('FONTNAME', (0, 0), (-1, -1), 'Courier-Bold'),
        ('FONTSIZE', (0, 0), (-1, -1), 13),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 8),
        ('TOPPADDING', (0, 0), (-1, -1), 8),
        ('GRID', (0, 0), (-1, -1), 0.5, colors.HexColor('#E7ECEF')),
        ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
    ]))
    flowables.append(tabla)

    flowables.append(Paragraph(
        'Guarda estos códigos en un lugar seguro. Cada uno solo puede usarse una vez '
        'y sirve para entrar si pierdes el acceso a tu aplicación autenticadora. '
        'No los compartas con nadie: quien tenga uno de estos códigos y tu contraseña '
        'puede iniciar sesión en tu cuenta.',
        estilo_alerta,
    ))

    documento.build(flowables)
    return respuesta_pdf(buffer, f'codigos-recuperacion-{usuario.username}')

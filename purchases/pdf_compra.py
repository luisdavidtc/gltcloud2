from io import BytesIO
from xml.sax.saxutils import escape

from django.utils.timezone import localtime
from reportlab.lib import colors
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import Image, KeepTogether, Paragraph, Spacer, Table, TableStyle

from company.models import Company
from core.pdf import crear_documento_pdf


VERDE = colors.HexColor('#007E70')
TINTA = colors.HexColor('#0F2F3A')
SUAVE = colors.HexColor('#EAF6F3')
BORDE = colors.HexColor('#CDDCD9')


def _dinero(valor):
    texto = f'{valor:,.2f}'.translate(str.maketrans(',.', '.,'))
    return f'$ {texto}'


def _logo(empresa):
    from company.models import BrandingSettings

    identidad = BrandingSettings.objects.filter(company__empresa=empresa).first()
    archivo = (identidad.logo_principal or identidad.logo_impresion) if identidad else None
    if not archivo:
        return ''
    try:
        with archivo.open('rb') as foto:
            return Image(BytesIO(foto.read()), width=62, height=56, kind='proportional', lazy=0)
    except (OSError, ValueError):
        return ''


def generar_comprobante(compra):
    buffer, doc = crear_documento_pdf(
        title=f'Comprobante de compra {compra.numero}', author='GLT Cloud',
        leftMargin=36, rightMargin=36, topMargin=36, bottomMargin=57,
    )
    normal = ParagraphStyle('compra', fontName='Helvetica', fontSize=9, leading=13, textColor=TINTA)
    titulo = ParagraphStyle('titulo', parent=normal, fontName='Helvetica-Bold', fontSize=18, leading=22)
    pequeno = ParagraphStyle('detalle', parent=normal, fontSize=8, leading=11)
    total = ParagraphStyle('total', parent=normal, fontName='Helvetica-Bold', fontSize=13, leading=17,
                           textColor=colors.white, alignment=2)
    def par(valor, estilo=normal):
        return Paragraph(escape(str(valor)).replace('\n', '<br/>'), estilo)

    def dato(etiqueta, valor):
        return Paragraph(f'<b>{escape(etiqueta)}</b><br/>{escape(str(valor or "—"))}', normal)

    empresa = compra.empresa
    ficha = Company.objects.filter(empresa=empresa).first()
    nombre = (ficha.nombre_comercial if ficha else '') or empresa.nombre_comercial
    nit = (ficha.nit if ficha else '') or empresa.nit
    moneda = ficha.moneda if ficha else Company.Moneda.COP
    responsable = compra.creado_por
    proveedor = compra.proveedor
    fecha = localtime(compra.fecha_confirmacion or compra.fecha).strftime('%d/%m/%Y · %H:%M')
    logo = _logo(empresa)
    identidad = [par(nombre, titulo), par(f'NIT {nit}', pequeno)] if nit else [par(nombre, titulo)]
    cabecera = Table(
        [[logo, identidad, [par('COMPROBANTE DE COMPRA', pequeno), par(compra.numero, titulo)]]]
        if logo else [[identidad, [par('COMPROBANTE DE COMPRA', pequeno), par(compra.numero, titulo)]]],
        colWidths=[84, doc.width - 244, 160] if logo else [doc.width - 160, 160],
    )
    cabecera.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, -1), SUAVE), ('LINEABOVE', (0, 0), (-1, 0), 3, VERDE),
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'), ('LEFTPADDING', (0, 0), (-1, -1), 13),
        ('TOPPADDING', (0, 0), (-1, -1), 15), ('BOTTOMPADDING', (0, 0), (-1, -1), 15),
    ]))
    datos = Table([
        [dato('Proveedor', proveedor.razon_social), dato('NIT / Cédula', proveedor.nit), dato('Confirmada', fecha)],
        [dato('Factura del proveedor', compra.numero_factura_proveedor),
         dato('Forma de pago', compra.get_forma_pago_display()),
         dato('Responsable', (responsable.get_full_name() or responsable.username) if responsable else '')],
    ], colWidths=[doc.width * .43, doc.width * .27, doc.width * .30])
    datos.setStyle(TableStyle([
        ('BOX', (0, 0), (-1, -1), .6, BORDE), ('LINEBELOW', (0, 0), (-1, 0), .6, BORDE),
        ('VALIGN', (0, 0), (-1, -1), 'TOP'), ('LEFTPADDING', (0, 0), (-1, -1), 10),
        ('TOPPADDING', (0, 0), (-1, -1), 8), ('BOTTOMPADDING', (0, 0), (-1, -1), 8),
    ]))
    items = list(compra.items.all())
    costo = 'Costo con IVA' if compra.costos_incluyen_iva else 'Costo unitario'
    filas = [['Código', 'Producto', 'Cant.', costo, 'Descuento', 'Importe']]
    for item in items:
        filas.append([
            par(item.producto.codigo, pequeno), par(item.producto.nombre),
            str(item.cantidad), _dinero(item.costo_unitario),
            _dinero(item.descuento), _dinero(item.subtotal),
        ])
    tabla = Table(filas, colWidths=[62, doc.width - 338, 35, 80, 72, 89], repeatRows=1)
    tabla.setStyle(TableStyle([
        ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'), ('FONTSIZE', (0, 0), (-1, -1), 8),
        ('BACKGROUND', (0, 0), (-1, 0), VERDE), ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
        ('TEXTCOLOR', (0, 1), (-1, -1), TINTA), ('ALIGN', (2, 0), (-1, -1), 'RIGHT'),
        ('VALIGN', (0, 0), (-1, -1), 'TOP'), ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, SUAVE]),
        ('LINEBELOW', (0, -1), (-1, -1), .6, BORDE),
        ('TOPPADDING', (0, 0), (-1, -1), 7), ('BOTTOMPADDING', (0, 0), (-1, -1), 7),
    ]))
    etiqueta_subtotal = 'Subtotal con IVA' if compra.costos_incluyen_iva else 'Subtotal'
    filas_totales = [
        [etiqueta_subtotal, _dinero(compra.subtotal)], ['Descuento', _dinero(compra.descuento_valor)],
    ]
    if compra.costos_incluyen_iva:
        filas_totales.extend([
            ['Base gravable', _dinero(compra.base_gravable)], ['IVA incluido', _dinero(compra.iva_valor)],
        ])
    else:
        filas_totales.append(['IVA', _dinero(compra.iva_valor)])
    if compra.otros_impuestos:
        filas_totales.append(['Otros impuestos', _dinero(compra.otros_impuestos)])
    filas_totales.append([f'TOTAL · {moneda}', par(_dinero(compra.total), total)])
    totales = Table(filas_totales, colWidths=[107, 119], hAlign='RIGHT')
    totales.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, -2), SUAVE), ('FONTSIZE', (0, 0), (-1, -1), 9),
        ('ALIGN', (1, 0), (1, -1), 'RIGHT'), ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('TOPPADDING', (0, 0), (-1, -1), 7), ('BOTTOMPADDING', (0, 0), (-1, -1), 7),
        ('BACKGROUND', (0, -1), (-1, -1), VERDE), ('TEXTCOLOR', (0, -1), (-1, -1), colors.white),
        ('FONTNAME', (0, -1), (0, -1), 'Helvetica-Bold'),
    ]))
    contenido = [cabecera, Spacer(1, 14), datos, Spacer(1, 15), tabla, Spacer(1, 14)]
    contenido.append(KeepTogether([
        par(f'Referencias: {len(items)} · Unidades: {sum(item.cantidad for item in items)}', pequeno),
        Spacer(1, 5), totales,
    ]))
    if compra.observaciones:
        contenido.extend([Spacer(1, 15), par('Observaciones', pequeno), par(compra.observaciones)])

    def pie(canvas, documento):
        canvas.setStrokeColor(BORDE)
        canvas.line(documento.leftMargin, 44, documento.pagesize[0] - documento.rightMargin, 44)
        canvas.setFont('Helvetica', 8)
        canvas.setFillColor(TINTA)
        canvas.drawString(documento.leftMargin, 29, 'Generado por GLT Cloud')
        canvas.drawRightString(documento.pagesize[0] - documento.rightMargin, 29, f'Página {documento.page}')

    doc.build(contenido, onFirstPage=pie, onLaterPages=pie)
    buffer.seek(0)
    return buffer

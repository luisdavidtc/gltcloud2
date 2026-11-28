"""PDF de la cotización que se envía al cliente.

Diseño minimalista con la estructura de una factura de venta (emisor,
cliente, detalle, totales) y los términos propios de una oferta comercial.
Solo cambia la presentación: `generar_pdf(cot)` conserva su firma y usa los
mismos datos de la cotización de siempre.
"""
from decimal import Decimal
from io import BytesIO
from xml.sax.saxutils import escape

from django.utils import timezone
from reportlab.lib import colors
from reportlab.lib.enums import TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas
from reportlab.platypus import (BaseDocTemplate, Frame, HRFlowable, Image, KeepTogether,
                                PageTemplate, Paragraph, Spacer, Table, TableStyle)

INK = colors.HexColor('#1f2933')
MUTED = colors.HexColor('#6b7280')
LINE = colors.HexColor('#d9dde1')
ACCENT = colors.HexColor('#0f766e')

MARGEN = 42
ANCHO = A4[0] - 2 * MARGEN  # 511 pt útiles


def _estilo(nombre, **kw):
    base = dict(fontName='Helvetica', fontSize=9, leading=12.5, textColor=INK)
    base.update(kw)
    return ParagraphStyle(nombre, **base)


S_TEXTO = _estilo('texto')
S_PEQ = _estilo('peq', fontSize=8, leading=11, textColor=MUTED)
S_ETIQUETA = _estilo('etiqueta', fontName='Helvetica-Bold', fontSize=7.5, leading=10, textColor=MUTED)
S_NOMBRE = _estilo('nombre', fontName='Helvetica-Bold', fontSize=13, leading=16)
S_NEGRITA = _estilo('negrita', fontName='Helvetica-Bold')
S_TITULO = _estilo('titulo', fontName='Helvetica-Bold', fontSize=7.5, leading=10, textColor=ACCENT, alignment=TA_RIGHT)
S_CODIGO = _estilo('codigo', fontName='Helvetica-Bold', fontSize=21, leading=25, alignment=TA_RIGHT)
S_NUM = _estilo('num', alignment=TA_RIGHT)
S_NUM_ETQ = _estilo('numetq', fontName='Helvetica-Bold', fontSize=7.5, leading=10, textColor=MUTED, alignment=TA_RIGHT)
S_TOTAL_E = _estilo('totale', fontName='Helvetica-Bold', fontSize=10.5, leading=14)
S_TOTAL_V = _estilo('totalv', fontName='Helvetica-Bold', fontSize=13, leading=16, textColor=ACCENT, alignment=TA_RIGHT)
S_TERMINOS = _estilo('terminos', fontSize=7.6, leading=10.4, textColor=colors.HexColor('#4b5563'))
S_FIRMA = _estilo('firma', fontSize=7.6, leading=10, textColor=MUTED)


def _p(valor, estilo=S_TEXTO):
    """Párrafo seguro: escapa el texto y respeta los saltos de línea."""
    return Paragraph(escape(str(valor)).replace('\n', '<br/>'), estilo)


def _cop(valor):
    """Pesos colombianos: $ 120.000,00"""
    texto = f'{Decimal(valor):,.2f}'
    # Espacio que no se parte: el «$» nunca queda separado de la cifra.
    return '$\u00a0' + texto.replace(',', '§').replace('.', ',').replace('§', '.')


def _fecha(valor):
    return valor.strftime('%d/%m/%Y')


def _logo(empresa, max_w=120, max_h=46):
    """Logo de la empresa con su proporción original; si no hay o no se
    puede leer, la cotización se genera igual sin él."""
    try:
        if not empresa.logo:
            return None
        ruta = empresa.logo.path
        ancho, alto = ImageReader(ruta).getSize()
        escala = min(max_w / ancho, max_h / alto, 1)
        img = Image(ruta, width=ancho * escala, height=alto * escala, hAlign='LEFT')
        img.mask = 'auto'
        return img
    except Exception:
        return None


def _lineas(*partes):
    return [p for p in partes if p]


def _bloque_emisor(cot):
    e = cot.empresa
    filas = []
    logo = _logo(e)
    if logo is not None:
        filas += [logo, Spacer(1, 6)]
    filas.append(_p(e.nombre_comercial, S_NOMBRE))
    if e.razon_social and e.razon_social.strip().lower() != e.nombre_comercial.strip().lower():
        filas.append(_p(e.razon_social, S_PEQ))
    ubicacion = ', '.join(_lineas(e.ciudad, e.departamento))
    contacto = ' · '.join(_lineas(e.telefono and f'Tel. {e.telefono}', e.email))
    detalle = _lineas(f'NIT {e.nit}', e.direccion, ubicacion, contacto)
    filas.append(Spacer(1, 3))
    filas += [_p(linea, S_PEQ) for linea in detalle]
    return filas


def _encabezado(cot):
    titulo = [_p('COTIZACIÓN', S_TITULO), _p(cot.codigo, S_CODIGO)]
    tabla = Table([[_bloque_emisor(cot), titulo]], colWidths=[ANCHO - 190, 190])
    tabla.setStyle(TableStyle([('VALIGN', (0, 0), (-1, -1), 'TOP'),
                               ('LEFTPADDING', (0, 0), (-1, -1), 0),
                               ('RIGHTPADDING', (0, 0), (-1, -1), 0),
                               ('TOPPADDING', (0, 0), (-1, -1), 0),
                               ('BOTTOMPADDING', (0, 0), (-1, -1), 0)]))
    return tabla


def _bloque_cliente(cot):
    c = cot.cliente
    documento = c.documento + (f'-{c.digito_verificacion}' if getattr(c, 'digito_verificacion', '') else '')
    try:
        tipo = c.get_tipo_identificacion_display()
    except Exception:
        tipo = 'Documento'
    contacto = ' · '.join(_lineas(c.telefono or getattr(c, 'celular', ''), c.email))
    ubicacion = ', '.join(_lineas(c.direccion, c.ciudad))
    filas = [_p('COTIZADO A', S_ETIQUETA), Spacer(1, 3), _p(c.nombre_completo, S_NEGRITA)]
    filas += [_p(linea, S_TEXTO) for linea in _lineas(f'{tipo}: {documento}', ubicacion, contacto)]
    return filas


def _bloque_documento(cot):
    emision = timezone.localtime(cot.fecha_creacion) if timezone.is_aware(cot.fecha_creacion) else cot.fecha_creacion
    asesor = cot.vendedor.get_full_name() or cot.vendedor.get_username()
    datos = [
        ['Fecha de emisión', _fecha(emision)],
        ['Válida hasta', _fecha(cot.fecha_validez)],
        ['Asesor', asesor],
        ['Estado', cot.get_estado_display()],
    ]
    filas = [[_p(k, S_PEQ), _p(v, S_NUM)] for k, v in datos]
    t = Table(filas, colWidths=[78, 105])
    t.setStyle(TableStyle([('VALIGN', (0, 0), (-1, -1), 'TOP'),
                           ('LEFTPADDING', (0, 0), (-1, -1), 0),
                           ('RIGHTPADDING', (0, 0), (-1, -1), 0),
                           ('TOPPADDING', (0, 0), (-1, -1), 1),
                           ('BOTTOMPADDING', (0, 0), (-1, -1), 1)]))
    return [_p('DETALLE DEL DOCUMENTO', S_ETIQUETA), Spacer(1, 3), t]


def _partes(cot):
    t = Table([[_bloque_cliente(cot), _bloque_documento(cot)]], colWidths=[ANCHO - 190, 190])
    t.setStyle(TableStyle([('VALIGN', (0, 0), (-1, -1), 'TOP'),
                           ('LEFTPADDING', (0, 0), (-1, -1), 0),
                           ('RIGHTPADDING', (0, 0), (-1, -1), 0),
                           ('TOPPADDING', (0, 0), (-1, -1), 0),
                           ('BOTTOMPADDING', (0, 0), (-1, -1), 0)]))
    return t


def _tabla_items(cot):
    filas = [[_p('DESCRIPCIÓN', S_ETIQUETA), _p('CANT.', S_NUM_ETQ), _p('PRECIO UNIT.', S_NUM_ETQ),
              _p('IVA', S_NUM_ETQ), _p('IMPORTE', S_NUM_ETQ)]]
    for d in cot.detalles.all():
        filas.append([_p(d.descripcion), _p(d.cantidad, S_NUM), _p(_cop(d.precio_unitario), S_NUM),
                      _p(f'{d.iva_porcentaje.normalize():f}%', S_NUM), _p(_cop(d.subtotal), S_NUM)])
    t = Table(filas, colWidths=[ANCHO - 295, 40, 92, 38, 125], repeatRows=1)
    t.setStyle(TableStyle([
        ('VALIGN', (0, 0), (-1, -1), 'TOP'),
        ('LEFTPADDING', (0, 0), (0, -1), 0), ('RIGHTPADDING', (-1, 0), (-1, -1), 0),
        ('TOPPADDING', (0, 0), (-1, -1), 6), ('BOTTOMPADDING', (0, 0), (-1, -1), 6),
        ('LINEBELOW', (0, 0), (-1, 0), 0.8, INK),
        ('LINEBELOW', (0, 1), (-1, -1), 0.4, LINE),
    ]))
    return t


def _totales(cot):
    desc_etq = 'Descuento'
    if cot.descuento_porcentaje:
        desc_etq += f' ({cot.descuento_porcentaje.normalize():f}%)'
    datos = [('Subtotal (IVA incluido)', cot.subtotal), (desc_etq, cot.descuento),
             ('Base gravable', cot.base_imponible), ('IVA incluido', cot.iva)]
    filas = [[_p(k, S_PEQ), _p(_cop(v), S_NUM)] for k, v in datos]
    filas.append([_p('TOTAL', S_TOTAL_E), _p(_cop(cot.total), S_TOTAL_V)])
    t = Table(filas, colWidths=[120, 160], hAlign='RIGHT')
    t.setStyle(TableStyle([
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('LEFTPADDING', (0, 0), (-1, -1), 0), ('RIGHTPADDING', (0, 0), (-1, -1), 0),
        ('TOPPADDING', (0, 0), (-1, -1), 2.5), ('BOTTOMPADDING', (0, 0), (-1, -1), 2.5),
        ('LINEABOVE', (0, -1), (-1, -1), 0.8, INK),
        ('TOPPADDING', (0, -1), (-1, -1), 7),
    ]))
    return t


def _terminos(cot):
    e = cot.empresa
    nombre = e.razon_social or e.nombre_comercial
    clausulas = [
        ('Naturaleza del documento',
         'La presente cotización es una oferta comercial informativa. No constituye factura de venta ni '
         'comprobante de pago y no reserva inventario. La factura electrónica se expedirá al perfeccionarse '
         'la venta, conforme a la normativa vigente.'),
        ('Vigencia',
         f'Esta oferta es válida hasta el {_fecha(cot.fecha_validez)}. Vencido ese plazo pierde efecto y los '
         'precios, descuentos y la disponibilidad podrán variar.'),
        ('Precios',
         'Valores expresados en pesos colombianos (COP) con IVA incluido, según se discrimina. No incluyen '
         'envío, instalación ni servicios adicionales que no estén descritos en esta cotización.'),
        ('Disponibilidad',
         'Los productos están sujetos a disponibilidad de inventario al momento de confirmar el pedido.'),
        ('Aceptación',
         'La oferta se entiende aceptada cuando el cliente la confirma por escrito (correo electrónico u '
         'orden de compra) dentro de la vigencia y, si aplica, realiza el pago o anticipo acordado. Con la '
         'aceptación se formaliza la venta y su facturación.'),
        ('Garantía',
         'Conforme a la ley y a las condiciones del fabricante o proveedor. No cubre daños por mal uso, '
         'golpes, humedad, manipulación por terceros ni desgaste normal.'),
        ('Protección de datos',
         f'Los datos personales contenidos en este documento se tratan conforme a la Ley 1581 de 2012 y a la '
         f'política de tratamiento de datos de {nombre}.'),
        ('Ley aplicable',
         'Esta oferta se rige por la legislación colombiana.'),
    ]
    items = [_p('TÉRMINOS Y CONDICIONES', S_ETIQUETA), Spacer(1, 4)]
    for n, (titulo, texto) in enumerate(clausulas, 1):
        items.append(Paragraph(f'<b>{n}. {escape(titulo)}.</b> {escape(texto)}', S_TERMINOS))
        items.append(Spacer(1, 2.5))
    return items


def _firmas(cot):
    asesor = cot.vendedor.get_full_name() or cot.vendedor.get_username()
    izq = [Spacer(1, 30), HRFlowable(width='100%', thickness=0.5, color=MUTED, spaceAfter=3),
           _p(f'Elaboró: {asesor}', S_FIRMA)]
    der = [Spacer(1, 30), HRFlowable(width='100%', thickness=0.5, color=MUTED, spaceAfter=3),
           _p('Aceptación del cliente: nombre, firma y fecha', S_FIRMA)]
    t = Table([[izq, '', der]], colWidths=[ANCHO / 2 - 20, 40, ANCHO / 2 - 20])
    t.setStyle(TableStyle([('VALIGN', (0, 0), (-1, -1), 'BOTTOM'),
                           ('LEFTPADDING', (0, 0), (-1, -1), 0), ('RIGHTPADDING', (0, 0), (-1, -1), 0)]))
    return t


class _LienzoNumerado(canvas.Canvas):
    """Pie de página en todas las hojas: código, emisor y «Página X de Y»."""

    def __init__(self, *args, pie='', **kwargs):
        super().__init__(*args, **kwargs)
        self._pie = pie
        self._paginas = []

    def showPage(self):
        self._paginas.append(dict(self.__dict__))
        self._startPage()

    def save(self):
        total = len(self._paginas)
        for estado in self._paginas:
            self.__dict__.update(estado)
            self.setStrokeColor(LINE)
            self.setLineWidth(0.4)
            self.line(MARGEN, 38, A4[0] - MARGEN, 38)
            self.setFont('Helvetica', 7.5)
            self.setFillColor(MUTED)
            self.drawString(MARGEN, 27, self._pie)
            self.drawRightString(A4[0] - MARGEN, 27, f'Página {self.getPageNumber()} de {total}')
            super().showPage()
        super().save()


def generar_pdf(cot):
    buffer = BytesIO()
    e = cot.empresa
    pie = f'{cot.codigo} · {e.razon_social or e.nombre_comercial} · NIT {e.nit} · Cotización comercial, no es factura'
    contenido = [
        _encabezado(cot), Spacer(1, 14),
        HRFlowable(width='100%', thickness=0.6, color=LINE), Spacer(1, 12),
        _partes(cot), Spacer(1, 20),
        _tabla_items(cot), Spacer(1, 14),
        KeepTogether([_totales(cot)]),
    ]
    if (cot.observaciones or '').strip():
        contenido += [Spacer(1, 16), _p('OBSERVACIONES', S_ETIQUETA), Spacer(1, 3), _p(cot.observaciones.strip())]
    contenido += [Spacer(1, 22), KeepTogether(_terminos(cot) + [Spacer(1, 6), _firmas(cot)])]
    doc = BaseDocTemplate(buffer, pagesize=A4, title=cot.codigo, author=e.nombre_comercial,
                          leftMargin=MARGEN, rightMargin=MARGEN, topMargin=44, bottomMargin=54)
    # Marco sin relleno interno: así textos, tablas y líneas comparten el mismo margen.
    marco = Frame(MARGEN, 54, ANCHO, A4[1] - 44 - 54, leftPadding=0, rightPadding=0,
                  topPadding=0, bottomPadding=0, id='cuerpo')
    doc.addPageTemplates([PageTemplate(id='cotizacion', frames=[marco])])
    doc.build(contenido, canvasmaker=lambda *a, **k: _LienzoNumerado(*a, pie=pie, **k))
    return buffer.getvalue()

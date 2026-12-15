"""Diseño A4 compartido para documentos comerciales generados por el ERP."""

from datetime import datetime
from decimal import Decimal
from io import BytesIO
from xml.sax.saxutils import escape

from django.http import HttpResponse
from django.utils import timezone
from django.utils.http import content_disposition_header
from reportlab.lib.colors import HexColor
from reportlab.lib.enums import TA_CENTER, TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen.canvas import Canvas
from reportlab.platypus import BaseDocTemplate, Frame, Image, PageTemplate, Paragraph, Spacer, Table, TableStyle

MARGEN = 42
ANCHO = A4[0] - 2 * MARGEN
CELESTE = HexColor('#d8edf2')
TINTA = HexColor('#111827')
LINEA = HexColor('#334155')

NORMAL = ParagraphStyle('a4_normal', fontName='Helvetica', fontSize=8, leading=10.5, textColor=TINTA)
NEGRITA = ParagraphStyle('a4_negrita', parent=NORMAL, fontName='Helvetica-Bold')
TITULO = ParagraphStyle('a4_titulo', parent=NEGRITA, fontSize=11, leading=13)
CENTRO = ParagraphStyle('a4_centro', parent=NEGRITA, alignment=TA_CENTER)
NUMERO = ParagraphStyle('a4_numero', parent=NORMAL, alignment=TA_RIGHT)
TOTAL = ParagraphStyle('a4_total', parent=NEGRITA, alignment=TA_RIGHT, fontSize=10, leading=12)


def parrafo(valor, estilo=NORMAL):
    texto = '' if valor is None else str(valor)
    return Paragraph(escape(texto).replace('\n', '<br/>'), estilo)


def fecha(valor, *, hora=False):
    if not valor:
        return ''
    if isinstance(valor, datetime) and timezone.is_aware(valor):
        valor = timezone.localtime(valor)
    return valor.strftime('%d/%m/%Y %H:%M' if hora else '%d/%m/%Y')


def moneda(valor, simbolo='$'):
    texto = f'{Decimal(valor):,.2f}'.translate(str.maketrans(',.', '.,'))
    return f'{simbolo} {texto}'


def cantidad(valor):
    return f'{Decimal(valor).normalize():f}'


def datos_cliente(cliente):
    documento = '-'.join(filter(None, (cliente.documento, cliente.digito_verificacion)))
    return [
        ('Nombre / razón social', cliente.nombre_completo),
        (cliente.get_tipo_identificacion_display(), documento),
        ('Dirección', cliente.direccion), ('Departamento', cliente.departamento),
        ('Ciudad', cliente.ciudad), ('Teléfono', cliente.celular or cliente.telefono),
        ('Correo', cliente.email),
    ]


def respuesta_pdf(datos, archivo, *, descargar=False):
    respuesta = HttpResponse(datos, content_type='application/pdf')
    respuesta['Content-Disposition'] = content_disposition_header(descargar, f'{archivo}.pdf')
    respuesta['Cache-Control'] = 'private, no-store'
    return respuesta


def _logo(archivos):
    for archivo in archivos:
        if not archivo:
            continue
        try:
            with archivo.open('rb') as fuente:
                datos = fuente.read(5 * 1024 * 1024 + 1)
            if len(datos) > 5 * 1024 * 1024:
                continue
            ancho, alto = ImageReader(BytesIO(datos)).getSize()
            escala = min(155 / ancho, 67 / alto)
            return Image(BytesIO(datos), ancho * escala, alto * escala, hAlign='RIGHT')
        except (OSError, ValueError, TypeError):
            continue
    return ''


def _tabla(filas, anchos, *, comandos=(), **opciones):
    tabla = Table(filas, colWidths=anchos, **opciones)
    tabla.setStyle(TableStyle([
        ('VALIGN', (0, 0), (-1, -1), 'TOP'),
        ('LEFTPADDING', (0, 0), (-1, -1), 4), ('RIGHTPADDING', (0, 0), (-1, -1), 4),
        ('TOPPADDING', (0, 0), (-1, -1), 3), ('BOTTOMPADDING', (0, 0), (-1, -1), 3),
        *comandos,
    ]))
    return tabla


def _datos(titulo, datos, ancho):
    filas = [[parrafo(titulo, NEGRITA), '']]
    filas += [[parrafo(etiqueta, NEGRITA), parrafo(valor)] for etiqueta, valor in datos if valor not in ('', None)]
    return _tabla(filas, [ancho * .38, ancho * .62], comandos=[
        ('SPAN', (0, 0), (1, 0)),
        ('TOPPADDING', (0, 1), (-1, -1), 1), ('BOTTOMPADDING', (0, 1), (-1, -1), 1),
    ])


class _Paginas(Canvas):
    def __init__(self, *args, pie='', **kwargs):
        super().__init__(*args, **kwargs)
        self.pie = pie
        self.paginas = []

    def showPage(self):
        self.paginas.append(dict(self.__dict__))
        self._startPage()

    def save(self):
        total = len(self.paginas)
        for estado in self.paginas:
            self.__dict__.update(estado)
            self.setFillColor(TINTA)
            self.setFont('Helvetica', 7)
            if self.pie:
                self.drawCentredString(A4[0] / 2, 39, self.pie)
            self.drawCentredString(A4[0] / 2, 25, f'Página {self.getPageNumber()} de {total}')
            super().showPage()
        super().save()


def generar_a4(*, empresa, config, titulo, referencia, contraparte, datos_contraparte,
               datos_documento, columnas, pesos, filas, unidades, totales,
               observaciones=(), firmas=(), condiciones=(), pie='', tamano_pagina=A4):
    """Dibuja datos y valores ya calculados por el documento que lo invoca."""
    emp = config['empresa']
    branding = config['branding']
    nombre = emp.razon_social or emp.nombre_comercial or empresa.razon_social or empresa.nombre_comercial
    identidad = [parrafo(nombre, TITULO)]
    if emp.nombre_comercial and emp.nombre_comercial != nombre:
        identidad.append(parrafo(emp.nombre_comercial, NEGRITA))
    direccion = ' · '.join(filter(None, (emp.direccion or empresa.direccion,
                                       emp.municipio or empresa.ciudad, emp.departamento or empresa.departamento)))
    identidad += [parrafo(f'{etiqueta}: {valor}') for etiqueta, valor in (
        ('NIT', emp.nit or empresa.nit), ('Dirección', direccion), ('Teléfono', emp.telefono or empresa.telefono),
        ('Correo', emp.correo or empresa.email), ('Régimen', emp.get_regimen_tributario_display()),
    ) if valor]
    logo = _logo((branding.logo_principal, branding.logo_impresion, empresa.logo))
    separacion = 12
    izq, der = ANCHO * .63, ANCHO * .37 - separacion
    exterior = [('LEFTPADDING', (0, 0), (-1, -1), 0), ('RIGHTPADDING', (0, 0), (-1, -1), 0)]
    contenido = [
        _tabla([[identidad, logo]], [ANCHO - 157, 157], comandos=exterior),
        Spacer(1, 12),
        _tabla([[
            _datos(contraparte, datos_contraparte, izq), '',
            _datos(f'DATOS DE {titulo}', [('Número', referencia), *datos_documento], der),
        ]], [izq, separacion, der], comandos=exterior),
        Spacer(1, 10),
    ]

    n = len(columnas)
    listado = [[parrafo(f'DETALLE · {titulo}', CENTRO)] + [''] * (n - 1)]
    listado.append([parrafo(col, CENTRO) for col in columnas])
    listado += [[parrafo(valor, NUMERO if i >= 2 else NORMAL) for i, valor in enumerate(fila)] for fila in filas]
    filas_minimas = 9 if condiciones else 16
    listado += [[''] * n for _ in range(max(0, filas_minimas - len(filas)))]
    listado.append(['', parrafo('TOTAL UNIDADES', NEGRITA), parrafo(cantidad(unidades), NUMERO)] + [''] * (n - 3))
    contenido.append(_tabla(listado, [ANCHO * peso / sum(pesos) for peso in pesos], repeatRows=2, splitInRow=1, comandos=[
        ('SPAN', (0, 0), (-1, 0)), ('BACKGROUND', (0, 0), (-1, 1), CELESTE),
        ('GRID', (0, 0), (-1, -1), .45, LINEA),
    ]))
    contenido.append(Spacer(1, 12))

    notas = [_tabla([[parrafo('OBSERVACIONES Y CONDICIONES COMERCIALES', CENTRO)]], [izq], comandos=[
        ('BACKGROUND', (0, 0), (-1, -1), CELESTE), ('BOX', (0, 0), (-1, -1), .45, LINEA),
    ])]
    notas += [parrafo(f'{etiqueta}: {valor}' if etiqueta else valor) for etiqueta, valor in observaciones if valor]
    filas_totales = [[parrafo(etiqueta, NEGRITA), parrafo(valor, NUMERO)] for etiqueta, valor in totales[:-1]]
    filas_totales.append([parrafo(totales[-1][0], NEGRITA), parrafo(totales[-1][1], TOTAL)])
    resumen = _tabla(filas_totales, [der * .53, der * .47], comandos=[
        ('LINEABOVE', (0, -1), (-1, -1), .65, LINEA),
    ])
    contenido.append(_tabla([[notas, '', resumen]], [izq, separacion, der], comandos=exterior, splitInRow=1))
    if condiciones:
        contenido += [Spacer(1, 10), parrafo('TÉRMINOS Y CONDICIONES', NEGRITA)]
        for etiqueta, valor in condiciones:
            contenido += [parrafo(f'{etiqueta}. {valor}'), Spacer(1, 2)]
    if firmas:
        mitad = (ANCHO - separacion) / 2
        columnas_firmas = [parrafo(firma) for firma in firmas]
        contenido += [Spacer(1, 17), _tabla([[columnas_firmas[0], '', columnas_firmas[1]]],
                                            [mitad, separacion, mitad], comandos=[
            ('LINEABOVE', (0, 0), (0, 0), .45, LINEA), ('LINEABOVE', (2, 0), (2, 0), .45, LINEA),
        ])]

    salida = BytesIO()
    documento = BaseDocTemplate(salida, pagesize=tamano_pagina, title=f'{titulo} {referencia}', author=nombre)
    marco = Frame(MARGEN, 54, ANCHO, tamano_pagina[1] - MARGEN - 54, leftPadding=0, bottomPadding=0,
                  rightPadding=0, topPadding=0)
    documento.addPageTemplates(PageTemplate(id='a4', frames=[marco]))
    documento.build(contenido, canvasmaker=lambda *a, **k: _Paginas(*a, pie=pie, **k))
    return salida.getvalue()

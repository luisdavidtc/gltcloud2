"""Documentos y mensajes de una venta: PDF de la factura, texto para WhatsApp
y normalización del teléfono. Solo LEE la venta; nunca la modifica."""

import io
import re
from decimal import Decimal
from urllib.parse import quote

from django.utils import timezone

from company.utils import obtener_configuracion_empresa


def referencia_venta(venta, facturacion):
    """'FE-000012' si tiene consecutivo de factura; si no, el nº interno V-00012."""
    if venta.numero_factura:
        pref = facturacion.prefijo_facturacion
        return f'{pref}-{venta.numero_factura}' if pref else venta.numero_factura
    return venta.numero


def _num(valor):
    s = f'{Decimal(valor):,.2f}'
    return s.replace(',', '#').replace('.', ',').replace('#', '.')


def pdf_factura(venta):
    """Factura POS en PDF A4 con la identidad de la empresa de la venta."""
    from company.pdf_a4 import cantidad, datos_cliente, fecha, generar_a4, moneda

    cfg = obtener_configuracion_empresa(venta.empresa)
    emp, facturacion = cfg['empresa'], cfg['facturacion']
    simbolo = emp.simbolo_moneda or '$'
    items = list(venta.items.select_related('producto'))
    totales = [('Subtotal', moneda(venta.subtotal, simbolo))]
    if venta.descuento_valor:
        totales.append(('Descuento', f'-{moneda(venta.descuento_valor, simbolo)}'))
    totales += [
        ('Base gravable', moneda(venta.total - venta.iva_valor, simbolo)),
        ('IVA incluido', moneda(venta.iva_valor, simbolo)), ('Total', moneda(venta.total, simbolo)),
    ]
    pagos = ' · '.join(
        f'{p.metodo_pago.nombre} {moneda(p.valor, simbolo)}'
        for p in venta.pagos.select_related('metodo_pago')
    )
    credito = getattr(venta, 'credito', None)
    saldo = moneda(credito.saldo_pendiente, simbolo) if credito else ''
    condiciones = [
        ('Cambios y devoluciones', facturacion.politica_devolucion),
        ('Información legal', facturacion.nota_legal),
    ]
    if facturacion.resolucion_dian:
        condiciones.append(('Resolución DIAN', ' · '.join(filter(None, (
            facturacion.resolucion_dian,
            f'Fecha: {fecha(facturacion.fecha_resolucion)}' if facturacion.fecha_resolucion else '',
            f'Vigente hasta: {fecha(facturacion.fecha_vencimiento_resolucion)}' if facturacion.fecha_vencimiento_resolucion else '',
        )))))
    if getattr(venta, 'cufe', ''):
        condiciones.append(('CUFE', venta.cufe))
    return generar_a4(
        empresa=venta.empresa, config=cfg, titulo='FACTURA DE VENTA',
        referencia=referencia_venta(venta, facturacion), contraparte='DATOS DEL CLIENTE',
        datos_contraparte=datos_cliente(venta.cliente),
        datos_documento=[
            ('Fecha', fecha(venta.fecha, hora=True)), ('Forma de pago', venta.forma_pago_display),
            ('Vendedor', venta.responsable_display), ('Estado', venta.get_estado_display()),
        ],
        columnas=['Referencia', 'Descripción', 'Cant.', 'Precio unitario', 'Descuento', 'Importe'],
        pesos=[72, 164, 40, 80, 70, 85],
        filas=[
            (item.producto.codigo, item.producto.nombre, cantidad(item.cantidad), moneda(item.precio_unitario, simbolo),
             moneda(item.descuento, simbolo) if item.descuento else '—', moneda(item.subtotal, simbolo))
            for item in items
        ],
        unidades=sum(item.cantidad for item in items), totales=totales,
        observaciones=[
            ('Pagos', pagos), ('Saldo pendiente', saldo),
            ('Vencimiento', fecha(credito.fecha_vencimiento) if credito else ''),
            ('Observaciones', venta.observaciones),
            ('', facturacion.mensaje_agradecimiento),
        ],
        condiciones=[(etiqueta, valor) for etiqueta, valor in condiciones if valor],
    )


# --- Texto y enlaces de comunicación -------------------------------------------------

def mensaje_whatsapp(venta):
    """Mensaje de venta con la plantilla de la empresa (Configuración → WhatsApp)."""
    cfg = obtener_configuracion_empresa(venta.empresa)
    emp, fac, wa = cfg['empresa'], cfg['facturacion'], cfg['whatsapp_cfg']
    datos = {'cliente': venta.cliente.nombre_completo, 'numero': referencia_venta(venta, fac),
             'total': f'{emp.simbolo_moneda or "$"}{_num(venta.total)}'}
    try:
        texto = wa.mensaje_venta.format(**datos)
    except (KeyError, IndexError, ValueError):     # plantilla con llaves desconocidas: no bloquear
        texto = f'Hola {datos["cliente"]}, gracias por tu compra #{datos["numero"]}. Total: {datos["total"]}.'
    return texto


def normalizar_telefono(numero, pais='57'):
    """Deja solo dígitos para wa.me. Un celular colombiano de 10 dígitos recibe el 57.
    Devuelve '' si no parece un teléfono válido."""
    digitos = re.sub(r'\D', '', numero or '')
    if digitos.startswith('00'):
        digitos = digitos[2:]
    if len(digitos) == 10 and digitos.startswith('3'):
        digitos = pais + digitos
    return digitos if 11 <= len(digitos) <= 15 else ''


def enlace_whatsapp(telefono, texto):
    return f'https://wa.me/{telefono}?text={quote(texto)}'


def pdf_nota(nota):
    """PDF de una nota crédito / débito, con referencia a la factura original."""
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import letter
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.lib.units import cm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    venta = nota.venta
    cfg = obtener_configuracion_empresa(venta.empresa)
    emp, fac = cfg['empresa'], cfg['facturacion']
    simbolo = emp.simbolo_moneda or '$'
    estilos = getSampleStyleSheet()
    chico = estilos['Normal'].clone('chico3', fontSize=8, leading=10)
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=letter, leftMargin=1.6 * cm, rightMargin=1.6 * cm,
                            topMargin=1.5 * cm, bottomMargin=1.5 * cm, title=nota.numero)
    nombre = 'NOTA CRÉDITO' if nota.tipo == 'credito' else 'NOTA DÉBITO'
    f = [Paragraph(f'<b>{emp.nombre_comercial or emp.razon_social}</b>', estilos['Title']),
         Paragraph(f'<b>{nombre} {nota.numero}</b>', estilos['Heading3']),
         Paragraph(f'Fecha: {timezone.localtime(nota.fecha):%d/%m/%Y %H:%M}<br/>'
                   f'Factura de referencia: {referencia_venta(venta, fac)}<br/>'
                   f'Cliente: {venta.cliente.nombre_completo} · Doc. {venta.cliente.documento}<br/>'
                   f'Motivo: {nota.get_motivo_display()}<br/>Detalle: {nota.detalle}', estilos['Normal']),
         Spacer(1, 8)]
    if nota.tipo == 'credito':
        filas = [['Producto', 'Cant.', 'Valor unit.', 'Subtotal']]
        for it in nota.items.select_related('producto'):
            filas.append([Paragraph(it.producto.nombre, chico), it.cantidad, f'{simbolo}{_num(it.valor_unitario)}', f'{simbolo}{_num(it.subtotal)}'])
        t = Table(filas, repeatRows=1, colWidths=[9.5 * cm, 2 * cm, 3.2 * cm, 3.3 * cm])
        t.setStyle(TableStyle([('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#1f2937')), ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
                               ('FONTSIZE', (0, 0), (-1, -1), 8), ('ALIGN', (1, 0), (-1, -1), 'RIGHT'),
                               ('GRID', (0, 0), (-1, -1), 0.25, colors.HexColor('#d1d5db'))]))
        f += [t, Spacer(1, 8)]
    f.append(Paragraph(f'<b>TOTAL {nombre}: {simbolo}{_num(nota.valor)}</b>', estilos['Heading4']))
    if nota.valor_a_cartera:
        f.append(Paragraph(f'Aplicado a la cartera (crédito del cliente): {simbolo}{_num(nota.valor_a_cartera)}', chico))
    if nota.metodo_pago_id:
        f.append(Paragraph(f'{"Reembolsado" if nota.tipo == "credito" else "Cobrado"} por: {nota.metodo_pago.nombre}', chico))
    doc.build(f)
    return buffer.getvalue()

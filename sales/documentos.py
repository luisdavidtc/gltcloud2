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
    """Factura tamaño carta en PDF (bytes), con los datos de la empresa de la venta."""
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import letter
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.lib.units import cm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    cfg = obtener_configuracion_empresa(venta.empresa)
    emp, fac = cfg['empresa'], cfg['facturacion']
    simbolo = emp.simbolo_moneda or '$'
    ref = referencia_venta(venta, fac)
    estilos = getSampleStyleSheet()
    normal = estilos['Normal']
    chico = normal.clone('chico', fontSize=8, leading=10)

    buffer = io.BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=letter, leftMargin=1.6 * cm, rightMargin=1.6 * cm,
                            topMargin=1.5 * cm, bottomMargin=1.5 * cm, title=f'Factura {ref}')
    f = [Paragraph(f'<b>{emp.nombre_comercial or emp.razon_social}</b>', estilos['Title'])]
    ident = ' · '.join(x for x in (
        emp.razon_social if emp.nombre_comercial and emp.razon_social != emp.nombre_comercial else '',
        f'NIT {emp.nit}' if emp.nit else '', emp.direccion, emp.municipio, f'Tel. {emp.telefono}' if emp.telefono else '',
        emp.correo) if x)
    if ident:
        f.append(Paragraph(ident, chico))
    f.append(Spacer(1, 8))
    titulo = 'FACTURA DE VENTA' if venta.estado != 'anulada' else 'FACTURA DE VENTA — ANULADA'
    f.append(Paragraph(f'<b>{titulo} {ref}</b>', estilos['Heading3']))
    cli = venta.cliente
    f.append(Paragraph(
        f'Fecha: {timezone.localtime(venta.fecha):%d/%m/%Y %H:%M}<br/>'
        f'Cliente: {cli.nombre_completo} · Doc. {cli.documento}'
        + (f'<br/>Teléfono: {cli.celular or cli.telefono}' if (cli.celular or cli.telefono) else '')
        + (f'<br/>Atendió: {venta.vendedor}' if venta.vendedor_id else ''), normal))
    f.append(Spacer(1, 8))

    filas = [['Producto', 'Cant.', 'Precio unit.', 'Desc.', 'Subtotal']]
    for it in venta.items.select_related('producto'):
        filas.append([Paragraph(it.producto.nombre, chico), it.cantidad, f'{simbolo}{_num(it.precio_unitario)}',
                      f'{simbolo}{_num(it.descuento)}' if it.descuento else '', f'{simbolo}{_num(it.subtotal)}'])
    t = Table(filas, repeatRows=1, colWidths=[8.2 * cm, 1.6 * cm, 3 * cm, 2.2 * cm, 3 * cm])
    t.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#1f2937')), ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
        ('FONTSIZE', (0, 0), (-1, -1), 8), ('ALIGN', (1, 0), (-1, -1), 'RIGHT'),
        ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, colors.HexColor('#f3f4f6')]),
        ('GRID', (0, 0), (-1, -1), 0.25, colors.HexColor('#d1d5db')), ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
    ]))
    f.append(t)
    f.append(Spacer(1, 8))

    base = venta.total - venta.iva_valor
    tot = [['Base gravable', f'{simbolo}{_num(base)}'], [f'IVA ({_num(venta.iva_porcentaje)}%)', f'{simbolo}{_num(venta.iva_valor)}']]
    if venta.descuento_valor:
        tot.insert(0, ['Descuento', f'-{simbolo}{_num(venta.descuento_valor)}'])
    tot.append(['TOTAL', f'{simbolo}{_num(venta.total)}'])
    tt = Table(tot, colWidths=[4 * cm, 3.6 * cm], hAlign='RIGHT')
    tt.setStyle(TableStyle([('FONTSIZE', (0, 0), (-1, -1), 9), ('ALIGN', (1, 0), (1, -1), 'RIGHT'),
                            ('FONTNAME', (0, -1), (-1, -1), 'Helvetica-Bold'), ('LINEABOVE', (0, -1), (-1, -1), 0.8, colors.black)]))
    f.append(tt)

    pagos = list(venta.pagos.select_related('metodo_pago'))
    if pagos:
        f.append(Spacer(1, 6))
        f.append(Paragraph('<b>Pagos:</b> ' + ' · '.join(f'{p.metodo_pago.nombre} {simbolo}{_num(p.valor)}' for p in pagos), chico))
    credito = getattr(venta, 'credito', None)
    if credito is not None:
        f.append(Paragraph(f'<b>Venta a crédito.</b> Saldo pendiente: {simbolo}{_num(credito.saldo_pendiente)}'
                           + (f' · vence {credito.fecha_vencimiento:%d/%m/%Y}' if credito.fecha_vencimiento else ''), chico))
    if venta.observaciones:
        f.append(Spacer(1, 4))
        f.append(Paragraph(f'Observaciones: {venta.observaciones}', chico))
    if getattr(cfg['facturacion'], 'mensaje_agradecimiento', ''):
        f.append(Spacer(1, 8))
        f.append(Paragraph(cfg['facturacion'].mensaje_agradecimiento, chico))
    doc.build(f)
    return buffer.getvalue()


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

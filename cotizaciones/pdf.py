"""Cotización comercial PDF en A4, con las condiciones de la oferta."""

from company.pdf_a4 import cantidad, datos_cliente, fecha, generar_a4, moneda
from company.utils import obtener_configuracion_empresa


def _terminos(cot):
    e = cot.empresa
    nombre = e.razon_social or e.nombre_comercial
    clausulas = [
        ('Naturaleza del documento',
         'La presente cotización es una oferta comercial informativa. No constituye factura de venta ni '
         'comprobante de pago y no reserva inventario. La factura electrónica se expedirá al perfeccionarse '
         'la venta, conforme a la normativa vigente.'),
        ('Vigencia',
         f'Esta oferta es válida hasta el {fecha(cot.fecha_validez)}. Vencido ese plazo pierde efecto y los '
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
    return clausulas


def generar_pdf(cot):
    config = obtener_configuracion_empresa(cot.empresa)
    simbolo = config['empresa'].simbolo_moneda or '$'
    asesor = cot.vendedor.get_full_name() or cot.vendedor.get_username()
    detalles = list(cot.detalles.select_related('producto'))
    totales = [('Subtotal (IVA incluido)', moneda(cot.subtotal, simbolo))]
    if cot.descuento:
        totales.append((f'Descuento ({cantidad(cot.descuento_porcentaje)} %)', f'-{moneda(cot.descuento, simbolo)}'))
    totales += [
        ('Base gravable', moneda(cot.base_imponible, simbolo)),
        ('IVA incluido', moneda(cot.iva, simbolo)), ('Total', moneda(cot.total, simbolo)),
    ]
    return generar_a4(
        empresa=cot.empresa, config=config, titulo='COTIZACIÓN', referencia=cot.codigo,
        contraparte='DATOS DEL CLIENTE', datos_contraparte=datos_cliente(cot.cliente),
        datos_documento=[
            ('Fecha de emisión', fecha(cot.fecha_creacion)), ('Válida hasta', fecha(cot.fecha_validez)),
            ('Asesor', asesor), ('Estado', cot.get_estado_display()),
        ],
        columnas=['Referencia', 'Descripción', 'Cant.', 'Precio unitario', 'IVA', 'Importe'],
        pesos=[72, 180, 42, 82, 45, 90],
        filas=[
            (item.producto.codigo, item.descripcion, cantidad(item.cantidad), moneda(item.precio_unitario, simbolo),
             f'{cantidad(item.iva_porcentaje)} %', moneda(item.subtotal, simbolo))
            for item in detalles
        ],
        unidades=sum(item.cantidad for item in detalles), totales=totales,
        observaciones=[('Observaciones', cot.observaciones)], condiciones=_terminos(cot),
        firmas=[f'Elaboró: {asesor}', 'Aceptación del cliente: nombre, firma y fecha'],
        pie='Cotización comercial · Consulte la vigencia y las condiciones de esta oferta.',
    )

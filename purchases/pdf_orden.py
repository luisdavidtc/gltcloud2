"""Adaptación de la orden de compra al documento comercial A4."""

from company.pdf_a4 import cantidad, fecha, generar_a4, moneda


def generar_pdf_orden(orden, config):
    proveedor = orden.proveedor
    simbolo = config['empresa'].simbolo_moneda or '$'
    items = list(orden.items.select_related('producto'))
    totales = [('Subtotal', moneda(orden.subtotal, simbolo))]
    if orden.descuento_valor:
        totales.append(('Descuento', f'-{moneda(orden.descuento_valor, simbolo)}'))
    totales += [
        (f'IVA ({cantidad(orden.iva_porcentaje)} %)', moneda(orden.iva_valor, simbolo)),
        ('Total', moneda(orden.total, simbolo)),
    ]
    return generar_a4(
        empresa=orden.empresa, config=config, titulo='ORDEN DE COMPRA', referencia=orden.numero,
        contraparte='DATOS DEL PROVEEDOR', datos_contraparte=[
            ('Razón social', proveedor.razon_social), ('Nombre comercial', proveedor.nombre_comercial),
            ('NIT', proveedor.nit), ('Dirección', proveedor.direccion),
            ('Departamento', proveedor.departamento), ('Ciudad', proveedor.ciudad),
            ('Contacto', proveedor.persona_contacto),
            ('Teléfono', proveedor.telefono or proveedor.celular), ('Correo', proveedor.correo),
        ],
        datos_documento=[
            ('Fecha', fecha(orden.fecha)), ('Entrega esperada', fecha(orden.fecha_esperada)),
            ('Forma de pago', orden.get_forma_pago_display()), ('Bodega destino', orden.bodega or 'Principal'),
            ('Estado', orden.get_estado_display()),
        ],
        columnas=['Referencia', 'Descripción', 'Cant.', 'Costo unitario', 'Descuento', 'Importe'],
        pesos=[72, 164, 40, 80, 70, 85],
        filas=[
            (it.producto.codigo, it.producto.nombre, cantidad(it.cantidad), moneda(it.costo_unitario, simbolo),
             moneda(it.descuento, simbolo) if it.descuento else '—', moneda(it.subtotal, simbolo))
            for it in items
        ],
        unidades=sum(it.cantidad for it in items), totales=totales,
        observaciones=[('Entrega esperada', fecha(orden.fecha_esperada)), ('Forma de pago', orden.get_forma_pago_display()),
                       ('Observaciones', orden.observaciones), ('Motivo de cancelación', orden.motivo_cancelacion)],
        firmas=[f'Elaboró: {orden.creado_por or ""}', f'Aprobó: {orden.aprobado_por or ""}'],
    )

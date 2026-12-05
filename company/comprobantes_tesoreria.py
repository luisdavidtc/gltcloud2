"""Renderiza comprobantes de documentos operativos existentes."""

from django.shortcuts import render

from .pdf_a4 import fecha, generar_a4, moneda, respuesta_pdf
from .utils import obtener_configuracion_empresa


def respuesta_comprobante(request, *, empresa, titulo, numero, concepto, valor, fecha_documento,
                          datos=(), contraparte=(), estado='', pdf_url=''):
    config = obtener_configuracion_empresa(empresa)
    identidad = config['empresa']
    importe = moneda(valor, identidad.simbolo_moneda or '$')
    campos = (('Fecha', fecha(fecha_documento)), ('Estado', estado), *datos)
    formato = request.GET.get('formato', 'ticket')
    if formato == 'pdf':
        pdf = generar_a4(
            empresa=empresa, config=config, titulo=titulo, referencia=numero,
            contraparte='Tercero', datos_contraparte=contraparte,
            datos_documento=campos, columnas=('Referencia', 'Concepto', 'Importe'), pesos=(1, 3, 1),
            filas=[(numero, concepto, importe)], unidades=1, totales=[('Total', importe)],
        )
        return respuesta_pdf(pdf, numero, descargar=request.GET.get('descargar') == '1')
    return render(request, 'company/comprobante_tesoreria.html', {
        'empresa': empresa, 'identidad': identidad, 'branding': config['branding'],
        'titulo': titulo, 'numero': numero, 'concepto': concepto, 'importe': importe,
        'campos': campos, 'contraparte': contraparte, 'pdf_url': pdf_url,
    })


def comprobante_ingreso(request, ingreso):
    return respuesta_comprobante(
        request, empresa=ingreso.empresa, titulo='Comprobante de ingreso', numero=ingreso.numero,
        concepto=ingreso.concepto, valor=ingreso.valor, fecha_documento=ingreso.fecha,
        estado=ingreso.get_estado_display(),
        datos=(('Medio de pago', ingreso.metodo_pago.nombre), ('Registrado por', str(ingreso.registrado_por))),
        contraparte=(('Cliente', ingreso.cliente.nombre_completo), ('Documento', ingreso.cliente.documento)),
        pdf_url='?comprobante=1&formato=pdf',
    )


def comprobante_gasto(request, gasto):
    return respuesta_comprobante(
        request, empresa=gasto.empresa, titulo='Comprobante de egreso', numero=gasto.numero,
        concepto=gasto.descripcion, valor=gasto.valor, fecha_documento=gasto.fecha,
        estado=gasto.get_estado_display(),
        datos=(('Medio de pago', gasto.metodo_pago.nombre), ('Categoría', gasto.categoria.nombre),
               ('Registrado por', str(gasto.registrado_por)), ('Referencia', gasto.numero_comprobante)),
        contraparte=(('Proveedor', str(gasto.proveedor) if gasto.proveedor else ''),),
        pdf_url='?comprobante=1&formato=pdf',
    )

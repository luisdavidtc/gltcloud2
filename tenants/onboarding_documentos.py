from copy import copy
from types import SimpleNamespace

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.http import Http404
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_safe
from django.views.decorators.clickjacking import xframe_options_sameorigin
from reportlab.lib.pagesizes import letter

from company.pdf_a4 import fecha, generar_a4, respuesta_pdf
from company.utils import obtener_configuracion_empresa

from .onboarding import acceso, estado_inicial


@login_required
@require_safe
@never_cache
@xframe_options_sameorigin
def muestra(request, formato):
    if not acceso(request):
        raise PermissionDenied
    estado = estado_inicial(request.empresa)
    if not estado or 'empresa' not in estado.completados:
        raise PermissionDenied
    if formato not in ('ticket', 'carta'):
        raise Http404
    config = obtener_configuracion_empresa(request.empresa)
    hoy = timezone.localtime()
    if formato == 'carta':
        datos = generar_a4(
            empresa=request.empresa, config=config, titulo='DOCUMENTO DE MUESTRA',
            referencia='MUESTRA', contraparte='CLIENTE', datos_contraparte=[('Nombre', 'Cliente de ejemplo')],
            datos_documento=[('Fecha', fecha(hoy, hora=True))], columnas=('Código', 'Producto', 'Cantidad', 'Importe'),
            pesos=(1, 4, 1, 2), filas=[('EJEMPLO', 'Producto de ejemplo', '1', '10.000')], unidades=1,
            totales=[('Total de ejemplo', '10.000')], observaciones=[('', 'Vista previa · Sin validez fiscal')],
            tamano_pagina=letter,
        )
        return respuesta_pdf(datos, 'documento-de-muestra.pdf')
    impresion = copy(config['impresion'])
    impresion.tamano_ticket = '80mm'
    venta = SimpleNamespace(fecha=hoy, subtotal=10000, total=10000, iva_valor=0, cufe='',
                            cliente_id=None, sesion_caja_id=None, iva_porcentaje=0, descuento_valor=0,
                            propina_voluntaria=0, estado='completada')
    producto = SimpleNamespace(nombre='Producto de ejemplo', codigo='EJEMPLO', unidad_medida='UND')
    item = SimpleNamespace(producto=producto, cantidad=1, precio_unitario=10000, subtotal=10000)
    return render(request, 'company/onboarding_ticket.html', {
        **config, 'impresion': impresion, 'venta': venta, 'items': [item], 'referencia_ticket': 'MUESTRA',
    })

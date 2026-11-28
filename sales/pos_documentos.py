"""Adaptador POS -> servicio existente de Cotizaciones. No crea ventas."""
from datetime import timedelta
from decimal import Decimal, InvalidOperation
from django.apps import apps
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import JsonResponse, QueryDict
from django.urls import reverse, NoReverseMatch
from django.utils import timezone
from django.views.decorators.http import require_POST

@require_POST
def guardar_documento_pos(request):
    if not request.user.is_authenticated or getattr(request, 'empresa', None) is None:
        return JsonResponse({'error': 'Se requiere usuario autenticado y empresa activa.'}, status=403)
    tipo = request.POST.get('tipo_documento')
    if tipo != 'cotizacion':
        return JsonResponse({'error': 'Este tipo de documento todavía no tiene un flujo de emisión conectado. No se ha registrado ninguna venta.'}, status=409)
    if not apps.is_installed('cotizaciones'):
        return JsonResponse({'error': 'El módulo Cotizaciones no está instalado. Instala y verifica primero su backend; este parche no crea sus tablas.'}, status=409)
    from cotizaciones.access import exigir
    from cotizaciones.forms import CotizacionForm, DetalleFormSet
    from cotizaciones.models import Cotizacion
    from cotizaciones.services import guardar
    try:
        empresa = exigir(request, 'add_cotizacion')
        # El resultado incluye PDF/detalle: comprobar también el permiso de consulta.
        exigir(request, 'view_cotizacion')
        # Resolver antes de guardar: evitar documentos creados con URLs sin integrar.
        reverse('cotizaciones:detalle', kwargs={'pk': 1})
        reverse('cotizaciones:pdf', kwargs={'pk': 1})
        reverse('cotizaciones:enviar', kwargs={'pk': 1})
        ids = request.POST.getlist('producto_id')
        cantidades = request.POST.getlist('cantidad')
        precios = request.POST.getlist('precio_unitario')
        descuentos = request.POST.getlist('descuento_item')
        if not 1 <= len(ids) <= 100 or len(cantidades) != len(ids) or len(precios) != len(ids):
            raise ValidationError('Agrega entre 1 y 100 productos con cantidades y precios completos.')
        # El modelo existente no soporta descuento monetario por línea.
        # Nunca descartarlo silenciosamente ni alterar el total esperado.
        if len(descuentos) != len(ids):
            raise ValidationError('Faltan los descuentos de las líneas.')
        for descuento in descuentos:
            valor = Decimal(descuento or '0')
            if not valor.is_finite() or valor != 0:
                raise ValidationError('El backend de Cotizaciones no admite descuentos por línea. Usa el descuento global (%) o amplía primero el modelo.')
        fecha = request.POST.get('fecha_validez') or str(timezone.localdate() + timedelta(days=15))
        data = QueryDict('', mutable=True)
        data.update({'cliente':request.POST.get('cliente',''), 'fecha_validez':fecha,
            'descuento_porcentaje':request.POST.get('descuento_porcentaje','0'),
            'observaciones':request.POST.get('observaciones',''),
            'lineas-TOTAL_FORMS':str(len(ids)), 'lineas-INITIAL_FORMS':'0',
            'lineas-MIN_NUM_FORMS':'1', 'lineas-MAX_NUM_FORMS':'100'})
        for i, (producto, cantidad, precio) in enumerate(zip(ids, cantidades, precios)):
            data.update({f'lineas-{i}-producto':producto, f'lineas-{i}-cantidad':cantidad,
                         f'lineas-{i}-precio_unitario':precio})
        cot = Cotizacion(empresa=empresa, vendedor=request.user)
        form = CotizacionForm(data, instance=cot, empresa=empresa)
        detalles = DetalleFormSet(data, instance=cot, prefix='lineas', form_kwargs={'empresa':empresa})
        valid_form, valid_lines = form.is_valid(), detalles.is_valid()
        if not valid_form or not valid_lines:
            errores = []
            for lista in form.errors.values(): errores.extend(str(e) for e in lista)
            for errors in detalles.errors:
                for lista in errors.values(): errores.extend(str(e) for e in lista)
            errores.extend(str(e) for e in detalles.non_form_errors())
            return JsonResponse({'error':' '.join(errores) or 'Corrige los datos del documento.'}, status=400)
        cot = guardar(request, form, detalles)
        from cotizaciones.correo import intentar_envio
        accion = request.POST.get('accion_documento', 'guardar')
        resultado_correo = (intentar_envio(request, cot) if accion in ('guardar', 'correo') else
            {'correo_enviado': False, 'correo_destinatario': '', 'correo_error': '', 'correo_omitido': True})
        return JsonResponse({'id':cot.pk, 'codigo':cot.codigo, 'total':str(cot.total),
            'fecha_validez':str(cot.fecha_validez), 'cliente_id':cot.cliente_id,
            'detalle_url':reverse('cotizaciones:detalle', kwargs={'pk':cot.pk}),
            'pdf_url':reverse('cotizaciones:pdf', kwargs={'pk':cot.pk}),
            'correo_url':reverse('cotizaciones:enviar', kwargs={'pk':cot.pk}),
            **resultado_correo})
    except PermissionDenied as exc:
        mensaje = str(exc).strip() or 'El módulo está desactivado o no tienes permiso para esta operación.'
        return JsonResponse({'error': mensaje}, status=403)
    except NoReverseMatch:
        return JsonResponse({'error':'Las rutas de Cotizaciones no están registradas. No se guardó el documento.'}, status=409)
    except (ValidationError, InvalidOperation) as exc:
        texto = ' '.join(exc.messages) if isinstance(exc, ValidationError) else 'Descuento no válido.'
        return JsonResponse({'error':texto}, status=400)

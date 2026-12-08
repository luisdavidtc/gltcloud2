from io import BytesIO

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.db import transaction
from django.http import FileResponse, Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_safe

from accounts.decorators import role_required
from core.modulos import requiere_modulo

from . import services
from .guias_forms import GuiaEnvioForm
from .guias_ia import extraer_guia
from .guias_models import GuiaEnvio
from .models import PedidoOnline


def _predeterminados(pedido):
    empresa = pedido.empresa
    tienda = getattr(empresa, 'tienda_config', None)
    return {
        'envia_nombre': tienda.nombre_visible if tienda else empresa.nombre_comercial,
        'envia_direccion': (tienda.direccion_contacto if tienda else '') or empresa.direccion,
        'envia_ciudad': empresa.ciudad,
        'envia_telefono': (tienda.telefono_contacto if tienda else '') or empresa.telefono,
        'recibe_nombre': pedido.cliente_nombre, 'recibe_documento': pedido.cliente_documento,
        'recibe_telefono': pedido.cliente_telefono, 'recibe_direccion': pedido.direccion_entrega,
        'recibe_ciudad': pedido.ciudad_entrega, 'observaciones': pedido.notas_cliente,
        'fecha_estimada': pedido.fecha_entrega_estimada,
    }


def _pedido(request, pk):
    return get_object_or_404(PedidoOnline.objects.select_related('empresa', 'venta'), pk=pk, empresa=request.empresa)


def _pagado(pedido):
    return pedido.estado_pago == 'aprobado' or bool(pedido.venta and pedido.venta.estado == 'completada')


@login_required
@role_required('admin', 'vendedor', 'gerente')
@requiere_modulo(services.CODIGO_MODULO)
@never_cache
@require_http_methods(['GET', 'POST'])
def editar(request, pk, guia_id=None):
    pedido = _pedido(request, pk)
    guia = get_object_or_404(pedido.guias_envio.defer('contenido_archivo'), pk=guia_id) if guia_id else GuiaEnvio(pedido=pedido)
    if request.method == 'POST' and request.POST.get('accion') == 'leer':
        archivo = request.FILES.get('archivo')
        if not archivo:
            return JsonResponse({'error': 'Selecciona primero la imagen o el PDF.'}, status=400)
        try:
            return JsonResponse({'campos': extraer_guia(request.empresa, archivo)})
        except ValidationError as error:
            return JsonResponse({'error': error.messages[0]}, status=400)

    formulario = GuiaEnvioForm(
        request.POST if request.method == 'POST' else None,
        request.FILES if request.method == 'POST' else None,
        initial={**_predeterminados(pedido), **guia.datos},
    )
    if request.method == 'POST' and formulario.is_valid():
        with transaction.atomic():
            pedido = PedidoOnline.objects.select_for_update().get(pk=pedido.pk, empresa=request.empresa)
            if formulario.cleaned_data['cobro'] == 'contraentrega' and (_pagado(pedido) or pedido.estado == PedidoOnline.Estado.CANCELADO):
                formulario.add_error('cobro', 'El pedido ya está pagado o cancelado y no admite recaudo.')
            else:
                guia.datos = formulario.datos_guia()
                archivo = formulario.cleaned_data['archivo']
                if archivo:
                    guia.nombre_archivo = archivo.name[:180]
                    guia.contenido_archivo = archivo.read()
                guia.save()
                pedido.eventos.create(
                    estado_anterior=pedido.estado, estado_nuevo=pedido.estado, usuario=request.user,
                    nota=f'Guía de envío {"actualizada" if guia_id else "registrada"}: {guia}'[:255],
                )
                messages.success(request, 'Guía guardada.')
                return redirect('tienda:pedido_detalle', pk=pedido.pk)
    return render(request, 'tienda/admin/guia_form.html', {
        'pedido': pedido, 'guia': guia, 'form': formulario,
        'seccion_activa': 'tienda_online', 'seccion_tienda': 'pedidos',
    })


@login_required
@role_required('admin', 'vendedor', 'gerente')
@requiere_modulo(services.CODIGO_MODULO)
@never_cache
@require_safe
def imprimir(request, pk, guia_id=None):
    pedido = _pedido(request, pk)
    guias = pedido.guias_envio.defer('contenido_archivo')
    guia = get_object_or_404(guias, pk=guia_id) if guia_id else guias.first()
    datos = {**_predeterminados(pedido), **(guia.datos if guia else {})}
    if pedido.estado == PedidoOnline.Estado.CANCELADO:
        cobro = 'Pedido cancelado · No recaudar'
    elif _pagado(pedido):
        cobro = 'Pagado · No recaudar'
    elif datos.get('cobro') == 'contraentrega':
        cobro = f"CONTRAENTREGA · Recaudar {datos['monto_recaudo']} {pedido.empresa.moneda}"
    elif datos.get('cobro') == 'sin_recaudo':
        cobro = 'Sin recaudo por la transportadora'
    else:
        cobro = 'Pago pendiente · Recaudo sin confirmar'
    return render(request, 'tienda/admin/guia_imprimir.html', {
        'pedido': pedido, 'datos': datos, 'cobro': cobro, 'items': pedido.items.select_related('producto'),
    })


@login_required
@role_required('admin', 'vendedor', 'gerente')
@requiere_modulo(services.CODIGO_MODULO)
@never_cache
@require_safe
def adjunto(request, pk, guia_id):
    pedido = _pedido(request, pk)
    guia = get_object_or_404(pedido.guias_envio, pk=guia_id)
    if not guia.contenido_archivo:
        raise Http404
    return FileResponse(BytesIO(guia.contenido_archivo), filename=guia.nombre_archivo, as_attachment=True,
                        content_type='application/octet-stream')

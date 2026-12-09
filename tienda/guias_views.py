from io import BytesIO

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.db import transaction
from django.http import FileResponse, Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_POST, require_safe

from accounts.decorators import role_required
from core.modulos import requiere_modulo

from . import services
from .guias_forms import GuiaEnvioForm
from .guias_ia import extraer_guia
from .guias_models import GuiaEnvio
from .guias_servicio import barras_code128, generar_interna, pagado, predeterminados, recaudo
from .models import PedidoOnline


def _pedido(request, pk):
    return get_object_or_404(PedidoOnline.objects.select_related('empresa', 'venta'), pk=pk, empresa=request.empresa)


@login_required
@role_required('admin', 'vendedor', 'gerente')
@requiere_modulo(services.CODIGO_MODULO)
@never_cache
@require_http_methods(['GET', 'POST'])
def editar(request, pk, guia_id=None):
    pedido = _pedido(request, pk)
    guia = get_object_or_404(pedido.guias_envio.defer('contenido_archivo'), pk=guia_id) if guia_id else GuiaEnvio(pedido=pedido)
    if request.method == 'POST' and request.POST.get('accion') == 'leer':
        if guia.interna:
            return JsonResponse({'error': 'Adjunta las guías de transportadora por separado.'}, status=400)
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
        initial={
            **predeterminados(pedido), 'monto_recaudo': pedido.total if guia.interna else None,
            **guia.datos, 'numero': guia.numero,
        },
    )
    if guia.interna:
        formulario.fields['numero'].disabled = True
        formulario.fields['transportadora'].disabled = True
        formulario.fields.pop('archivo')
    if request.method == 'POST' and formulario.is_valid():
        with transaction.atomic():
            pedido = PedidoOnline.objects.select_for_update().get(pk=pedido.pk, empresa=request.empresa)
            if formulario.cleaned_data['cobro'] == 'contraentrega' and (pagado(pedido) or pedido.estado == PedidoOnline.Estado.CANCELADO):
                formulario.add_error('cobro', 'El pedido ya está pagado o cancelado y no admite recaudo.')
            elif guia.interna and formulario.cleaned_data['cobro'] == 'contraentrega' and (
                formulario.cleaned_data['monto_recaudo'] != pedido.total
            ):
                formulario.add_error('monto_recaudo', 'El recaudo de la guía propia debe coincidir con el total del pedido.')
            else:
                guia.datos = formulario.datos_guia()
                if guia.interna:
                    guia.datos.pop('numero', None)
                archivo = formulario.cleaned_data.get('archivo')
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
    from company.utils import obtener_configuracion_empresa

    guia = get_object_or_404(guias, pk=guia_id) if guia_id else guias.order_by('-interna', '-id').first()
    datos = {**predeterminados(pedido), **(guia.datos if guia else {})}
    cfg = obtener_configuracion_empresa(pedido.empresa)
    datos['envia_cp'] = datos.get('envia_cp') or cfg['empresa'].codigo_postal
    datos['numero'] = guia.numero if guia else ''
    cobro, monto = recaudo(pedido, datos)
    branding = cfg['branding']
    tienda = getattr(pedido.empresa, 'tienda_config', None)
    logo = branding.logo_impresion or (tienda.logo if tienda else None) or branding.logo_principal
    return render(request, 'tienda/admin/guia_imprimir.html', {
        'pedido': pedido, 'datos': datos, 'cobro': cobro, 'monto': monto,
        'items': pedido.items.select_related('producto'), 'logo': logo,
        'guia_externa': bool(guia and not guia.interna),
        'barcode': barras_code128(datos['numero']),
    })


@login_required
@role_required('admin', 'vendedor', 'gerente')
@requiere_modulo(services.CODIGO_MODULO)
@require_POST
def interna(request, pk):
    from .domicilios_services import configuracion_activa

    pedido = _pedido(request, pk)
    try:
        guia = generar_interna(pedido, request.user, origen=configuracion_activa(request.empresa))
    except ValueError as error:
        messages.error(request, str(error))
        return redirect('tienda:pedido_detalle', pk=pk)
    return redirect('tienda:guia_editar', pk=pk, guia_id=guia.pk)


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

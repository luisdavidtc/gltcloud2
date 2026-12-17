from datetime import timedelta
from uuid import uuid4

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from urllib.parse import urlencode
from django.utils import timezone
from django.views.decorators.http import require_GET

from cashregister.services import caja_abierta_para_operador
from core.modulos import requiere_modulo
from security.privilegios import es_dueno, tiene_permiso
from sales.models import Sale

from .models import AccesoCobroSalon, PedidoSalon
from .operacion_salon import ABIERTOS, auditar, bloquear_empresa, empresa_salon, enviar_comandas
from .views import empresa_autorizada


def puede_cobrar_cuenta(request, empresa):
    usuario = request.user
    if usuario.is_superuser or es_dueno(request):
        return True
    rol = getattr(request, 'rol_en_empresa', None) or usuario.role
    if rol == usuario.Roles.CAJERO or tiene_permiso(request, 'ventas.crear'):
        return True
    return rol == usuario.Roles.MESERO and AccesoCobroSalon.objects.filter(
        empresa=empresa, usuario=usuario, puede_cobrar=True,
    ).exists()


@login_required
@requiere_modulo('gastronomia')
@require_GET
def cobrar_salon(request, pk):
    """Reserva brevemente una cuenta y abre el POS estándar en modo cuenta."""
    empresa = empresa_salon(request)
    if not puede_cobrar_cuenta(request, empresa):
        raise PermissionDenied
    pedido = get_object_or_404(PedidoSalon.objects.select_related('mesa__zona', 'mesero'), pk=pk, empresa=empresa)

    if request.GET.get('liberar') == '1':
        with transaction.atomic():
            bloquear_empresa(empresa)
            pedido = get_object_or_404(PedidoSalon.objects.select_for_update(), pk=pk, empresa=empresa)
            if (pedido.cobro_usuario_id == request.user.pk
                    and request.GET.get('token') == pedido.cobro_token):
                pedido.cobro_usuario = None
                pedido.cobro_hasta = None
                pedido.cobro_token = ''
                pedido.save(update_fields=('cobro_usuario', 'cobro_hasta', 'cobro_token'))
        return redirect('gastronomia:cuenta_salon', pk=pk)

    if pedido.estado == PedidoSalon.Estado.CERRADO:
        venta = pedido.lineas.filter(venta__isnull=False).values_list('venta_id', flat=True).first()
        return redirect('sales:sale_detail', pk=venta) if venta else redirect('gastronomia:tablero_salon')
    if pedido.estado not in ABIERTOS:
        return redirect('gastronomia:tablero_salon')

    sesion = caja_abierta_para_operador(request.user, empresa)
    if sesion is None:
        return render(request, 'gastronomia/sin_caja_salon.html', {'pedido': pedido})
    sin_enviar = pedido.lineas.filter(anulada__isnull=True, venta__isnull=True, comanda__isnull=True).exists()
    if sin_enviar and request.GET.get('enviar') == '1':
        with transaction.atomic():
            bloquear_empresa(empresa)
            pedido = get_object_or_404(PedidoSalon.objects.select_for_update(), pk=pk, empresa=empresa)
            enviar_comandas(request, pedido)
        sin_enviar = False
    if sin_enviar and request.GET.get('sin_enviar') != '1':
        return render(request, 'gastronomia/confirmar_cobro_salon.html', {
            'pedido': pedido, 'sin_enviar': True,
        })

    with transaction.atomic():
        bloquear_empresa(empresa)
        pedido = get_object_or_404(PedidoSalon.objects.select_for_update(), pk=pk, empresa=empresa)
        ahora = timezone.now()
        if pedido.estado not in ABIERTOS:
            return redirect('gastronomia:tablero_salon')
        token = request.GET.get('token', '')
        vigente = bool(pedido.cobro_hasta and pedido.cobro_hasta > ahora)
        if vigente and (
            pedido.cobro_usuario_id != request.user.pk or not token or token != pedido.cobro_token
        ):
            messages.error(request, 'Esta cuenta ya se está cobrando en otra caja. Intenta de nuevo en unos minutos.')
            return redirect('gastronomia:cuenta_salon', pk=pk)
        if not vigente:
            token = uuid4().hex
        pedido.cobro_usuario = request.user
        pedido.cobro_hasta = ahora + timedelta(minutes=10)
        pedido.cobro_token = token
        pedido.save(update_fields=('cobro_usuario', 'cobro_hasta', 'cobro_token'))
        auditar(request, pedido, 'Abrió cobro de cuenta en POS', caja=sesion.pk)
    return redirect(f"{reverse('sales:sale_create')}?{urlencode({'cuenta_salon': pedido.pk, 'token': token})}")


@login_required
@requiere_modulo('gastronomia')
@require_GET
def comprobante_cobro(request, pk):
    empresa = empresa_salon(request)
    if not puede_cobrar_cuenta(request, empresa):
        raise PermissionDenied
    pedido = get_object_or_404(PedidoSalon, pk=pk, empresa=empresa, estado=PedidoSalon.Estado.CERRADO)
    venta = Sale.objects.filter(empresa=empresa, lineas_salon__pedido=pedido).select_related(
        'cliente', 'vendedor', 'sesion_caja__caja',
    ).prefetch_related('items__producto', 'pagos__metodo_pago').distinct().order_by('-pk').first()
    if venta is None:
        raise PermissionDenied('El comprobante ya no está disponible para esta cuenta.')
    return render(request, 'gastronomia/comprobante_cobro.html', {'pedido': pedido, 'venta': venta})

from decimal import Decimal
from uuid import NAMESPACE_URL, uuid5

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.http import QueryDict
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_http_methods

from cashregister.services import caja_abierta_de
from clients.models import Client
from company.models import PaymentMethod
from core.modulos import requiere_modulo
from sales.views import sale_create

from .models import PedidoSalon, SolicitudVentaReceta
from .operacion_salon import ABIERTOS, auditar, bloquear_empresa, empresa_salon
from .views import empresa_autorizada


class CobrarSalonForm(forms.Form):
    cliente = forms.ModelChoiceField(queryset=Client.objects.none(), empty_label='Consumidor final', required=False)
    lineas = forms.ModelMultipleChoiceField(
        queryset=None, label='Platos a cobrar', widget=forms.CheckboxSelectMultiple,
    )
    confirmar_faltantes = forms.BooleanField(
        label='Confirmo faltantes de ingredientes si la política de inventario lo permite', required=False,
    )

    def __init__(self, *args, pedido, disponibles, metodos, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['cliente'].queryset = Client.objects.filter(empresa=pedido.empresa)
        self.fields['lineas'].queryset = disponibles
        self.fields['lineas'].label_from_instance = lambda linea: f'{linea.cantidad} × {linea.nombre} · {linea.subtotal}'
        for numero in range(1, 4):
            self.fields[f'metodo_{numero}'] = forms.ModelChoiceField(
                queryset=metodos, required=False, label=f'Medio de pago {numero}',
            )
            self.fields[f'valor_{numero}'] = forms.DecimalField(
                min_value=Decimal('.01'), max_digits=14, decimal_places=2, required=False, label=f'Valor {numero}',
            )

    def clean(self):
        datos = super().clean()
        pagos = []
        for numero in range(1, 4):
            metodo, valor = datos.get(f'metodo_{numero}'), datos.get(f'valor_{numero}')
            if (metodo is None) != (valor is None):
                self.add_error(f'valor_{numero}', 'Selecciona el medio e indica su valor.')
            if metodo and valor:
                pagos.append((metodo, valor))
        if datos.get('lineas') and sum(valor for _, valor in pagos) != sum(linea.subtotal for linea in datos['lineas']):
            self.add_error(None, 'El pago debe coincidir con el total de los platos seleccionados.')
        datos['pagos'] = pagos
        return datos


def registrar_cobro(request, pedido, datos, sesion):
    lineas = sorted(datos['lineas'], key=lambda linea: linea.pk)
    cliente = datos['cliente']
    if cliente is None:
        cliente, _ = Client.objects.get_or_create(
            empresa=pedido.empresa, documento='CF-000000',
            defaults={'nombre': 'Cliente', 'apellido': 'Mostrador'},
        )
    token = uuid5(NAMESPACE_URL, f"salon:{pedido.pk}:{','.join(str(linea.pk) for linea in lineas)}").hex
    cobro = QueryDict(mutable=True)
    cobro.update({
        'origen': 'salon', 'cliente': str(cliente.pk), 'descuento_porcentaje': '0',
        'observaciones': f'Cuenta de salón #{pedido.pk} · Mesero: {pedido.mesero.username}',
        'token_receta_pos': token, 'sesion_caja_pos': str(sesion.pk),
        'confirmar_stock_receta': 'on' if datos['confirmar_faltantes'] else '',
    })
    cobro.setlist('producto_id', [str(linea.plato.producto_empresa.producto_id) for linea in lineas])
    cobro.setlist('cantidad', [str(linea.cantidad) for linea in lineas])
    cobro.setlist('precio_unitario', [str(linea.precio) for linea in lineas])
    cobro.setlist('descuento_item', ['0'] * len(lineas))
    cobro.setlist('pago_metodo', [str(metodo.pk) for metodo, _ in datos['pagos']])
    cobro.setlist('pago_valor', [str(valor) for _, valor in datos['pagos']])
    # Reutiliza la validación, inventario, consecutivos, cobro y Caja del POS.
    # El formulario original nunca puede enviar las líneas o precios de la venta.
    original = request.POST
    try:
        request.POST = cobro
        sale_create(request)
    finally:
        request.POST = original
    enlace = SolicitudVentaReceta.objects.filter(
        empresa=pedido.empresa, usuario=request.user, token=token,
    ).select_related('venta').first()
    if enlace is None:
        return None
    ids = [linea.pk for linea in lineas]
    pedido.lineas.filter(pk__in=ids, venta__isnull=True).update(venta=enlace.venta)
    auditar(request, pedido, 'Cobró líneas de la cuenta de salón', venta=enlace.venta_id, lineas=ids)
    if not pedido.lineas.filter(anulada__isnull=True, venta__isnull=True).exists():
        pedido.estado = PedidoSalon.Estado.CERRADO
        pedido.cerrado = timezone.now()
        pedido.save(update_fields=['estado', 'cerrado'])
        pedido.mesa.por_limpiar = True
        pedido.mesa.save(update_fields=['por_limpiar'])
    return enlace.venta


@login_required
@requiere_modulo('gastronomia')
@require_http_methods(['GET', 'POST'])
def cobrar_salon(request, pk):
    empresa = empresa_salon(request)
    empresa_autorizada(request, 'ventas.crear')
    sesion = caja_abierta_de(request.user, empresa)
    metodos = (sesion.filtrar_metodos(PaymentMethod.activos_de(empresa)).exclude(
        codigo__in=('credito', 'saldo_favor'),
    ) if sesion else PaymentMethod.objects.none())
    with transaction.atomic():
        if request.method == 'POST':
            bloquear_empresa(empresa)
        pedido = get_object_or_404(PedidoSalon, pk=pk, empresa=empresa)
        if pedido.estado not in ABIERTOS:
            if pedido.estado == PedidoSalon.Estado.CERRADO:
                linea = pedido.lineas.filter(venta__isnull=False).order_by('-venta_id').first()
                if linea:
                    return redirect('sales:sale_detail', pk=linea.venta_id)
            return redirect('gastronomia:tablero_salon')
        disponibles = pedido.lineas.filter(
            anulada__isnull=True, venta__isnull=True, comanda__isnull=False,
        ).select_related('plato__producto_empresa').order_by('pk')
        form = CobrarSalonForm(
            request.POST if request.method == 'POST' else None, pedido=pedido, disponibles=disponibles,
            metodos=metodos, initial={'lineas': list(disponibles.values_list('pk', flat=True))},
        )
        if request.method == 'POST' and sesion and form.is_valid():
            venta = registrar_cobro(request, pedido, form.cleaned_data, sesion)
            if venta:
                return redirect('sales:sale_detail', pk=venta.pk)
            messages.error(request, 'No se registró el cobro. Revisa los avisos del POS.')
    return render(request, 'gastronomia/cobrar_salon.html', {
        'pedido': pedido, 'form': form, 'sesion': sesion, 'habilitado': disponibles.exists(),
        'pendiente': sum(linea.subtotal for linea in pedido.lineas.filter(anulada__isnull=True, venta__isnull=True)),
    })

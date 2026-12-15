from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, transaction
from django.db.models import Prefetch
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_http_methods, require_POST, require_safe

from core.modulos import requiere_modulo
from security.privilegios import tiene_permiso

from .menu import LineaPedidoForm, platos_de
from .models import ComandaSalon, EstacionPreparacion, LineaSalon, MesaSalon, PedidoSalon, ZonaSalon
from .views import empresa_autorizada

ESTADOS_ACTIVOS = (PedidoSalon.Estado.ABIERTO, PedidoSalon.Estado.CUENTA)


class ZonaForm(forms.ModelForm):
    class Meta:
        model = ZonaSalon
        fields = ('nombre',)


class MesaForm(forms.ModelForm):
    fila = forms.IntegerField(min_value=1, max_value=8)
    columna = forms.IntegerField(min_value=1, max_value=8)
    capacidad = forms.IntegerField(min_value=1, max_value=99)

    class Meta:
        model = MesaSalon
        fields = ('nombre', 'capacidad', 'fila', 'columna')


@login_required
@requiere_modulo('gastronomia')
@require_http_methods(['GET', 'POST'])
def plano(request, zona_id=None):
    empresa = empresa_autorizada(request, 'gastronomia.panel')
    editar = tiene_permiso(request, 'gastronomia.configurar')
    zonas = ZonaSalon.objects.filter(empresa=empresa)
    zona = get_object_or_404(zonas, pk=zona_id) if zona_id else zonas.first()
    zona_form = ZonaForm()
    mesa_form = MesaForm()
    if request.method == 'POST':
        if not editar:
            raise PermissionDenied
        accion = request.POST.get('accion')
        if accion == 'zona':
            zona_form = ZonaForm(request.POST)
            if zona_form.is_valid():
                nueva, _ = ZonaSalon.objects.get_or_create(empresa=empresa, nombre=zona_form.cleaned_data['nombre'])
                return redirect('gastronomia:zona', zona_id=nueva.pk)
        elif accion == 'mesa' and zona:
            mesa_form = MesaForm(request.POST)
            if mesa_form.is_valid():
                mesa = mesa_form.save(commit=False)
                mesa.zona = zona
                try:
                    with transaction.atomic():
                        mesa.save()
                except IntegrityError:
                    mesa_form.add_error(None, 'La posición o el nombre de la mesa ya está en uso.')
                else:
                    return redirect('gastronomia:zona', zona_id=zona.pk)
    activos = PedidoSalon.objects.filter(empresa=empresa, estado__in=ESTADOS_ACTIVOS)
    mesas = zona.mesas.prefetch_related(
        Prefetch('pedidos', queryset=activos.select_related('mesero'), to_attr='pedidos_activos'),
    ) if zona else []
    return render(request, 'gastronomia/plano.html', {
        'zonas': zonas, 'zona': zona, 'mesas': mesas, 'editar': editar,
        'zona_form': zona_form, 'mesa_form': mesa_form,
        'para_llevar': activos.filter(mesa__isnull=True) if editar else activos.filter(
            mesa__isnull=True, mesero=request.user,
        ),
    })


class PosicionForm(forms.Form):
    fila = forms.IntegerField(min_value=1, max_value=8)
    columna = forms.IntegerField(min_value=1, max_value=8)


@login_required
@requiere_modulo('gastronomia')
@require_POST
def mover_mesa(request, pk):
    empresa = empresa_autorizada(request, 'gastronomia.configurar')
    mesa = get_object_or_404(MesaSalon, pk=pk, zona__empresa=empresa)
    form = PosicionForm(request.POST)
    if form.is_valid():
        try:
            with transaction.atomic():
                MesaSalon.objects.filter(pk=mesa.pk).update(**form.cleaned_data)
        except IntegrityError:
            messages.error(request, 'Ya hay una mesa en esa posición.')
    else:
        messages.error(request, 'Elige una posición dentro del plano.')
    return redirect('gastronomia:zona', zona_id=mesa.zona_id)


@login_required
@requiere_modulo('gastronomia')
@require_POST
@transaction.atomic
def reservar_mesa(request, pk):
    empresa = empresa_autorizada(request, 'gastronomia.configurar')
    mesa = get_object_or_404(MesaSalon.objects.select_for_update(), pk=pk, zona__empresa=empresa)
    if mesa.pedidos.filter(estado__in=ESTADOS_ACTIVOS).exists():
        messages.error(request, 'La mesa tiene un pedido abierto.')
    else:
        mesa.reservada = request.POST.get('reservada') == '1'
        mesa.save(update_fields=['reservada'])
    return redirect('gastronomia:zona', zona_id=mesa.zona_id)


@login_required
@requiere_modulo('gastronomia')
@require_POST
@transaction.atomic
def abrir_pedido(request, mesa_id=None):
    empresa = empresa_autorizada(request, 'gastronomia.panel')
    if mesa_id is None:
        pedido = PedidoSalon.objects.create(empresa=empresa, mesero=request.user)
    else:
        mesa = get_object_or_404(MesaSalon.objects.select_for_update(), pk=mesa_id, zona__empresa=empresa)
        pedido, _ = PedidoSalon.objects.filter(estado__in=ESTADOS_ACTIVOS).get_or_create(
            empresa=empresa, mesa=mesa, defaults={'mesero': request.user},
        )
        if pedido.mesero_id != request.user.pk and not tiene_permiso(request, 'gastronomia.configurar'):
            raise PermissionDenied
        if mesa.reservada:
            mesa.reservada = False
            mesa.save(update_fields=['reservada'])
    return redirect('gastronomia:pedido_salon', pk=pedido.pk)


class PlatoPedidoField(forms.ModelChoiceField):
    def label_from_instance(self, plato):
        producto = plato.producto_empresa
        return f'{producto.producto.nombre} · {producto.precio_venta}'


class AgregarPlatoForm(LineaPedidoForm):
    plato = PlatoPedidoField(queryset=None)
    field_order = ('plato', 'cantidad', 'indicaciones')

    def __init__(self, *args, empresa, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['plato'].queryset = platos_de(empresa).filter(visible=True, producto_empresa__activo=True)


@login_required
@requiere_modulo('gastronomia')
@require_http_methods(['GET', 'POST'])
def pedido_salon(request, pk):
    empresa = empresa_autorizada(request, 'gastronomia.panel')
    administrar = tiene_permiso(request, 'gastronomia.configurar')
    pedidos = PedidoSalon.objects.filter(empresa=empresa, estado__in=ESTADOS_ACTIVOS)
    if not administrar:
        pedidos = pedidos.filter(mesero=request.user)
    form = AgregarPlatoForm(empresa=empresa, initial={'cantidad': 1})
    with transaction.atomic():
        pedido = get_object_or_404(pedidos.select_for_update(), pk=pk)
        if request.method == 'POST':
            accion = request.POST.get('accion')
            if accion == 'agregar':
                form = AgregarPlatoForm(request.POST, empresa=empresa)
                if form.is_valid():
                    datos = form.cleaned_data.copy()
                    producto = datos['plato'].producto_empresa
                    LineaSalon.objects.create(
                        pedido=pedido, nombre=producto.producto.nombre, precio=producto.precio_venta,
                        estacion=datos['plato'].estacion, **datos,
                    )
                    pedido.estado = PedidoSalon.Estado.ABIERTO
                    pedido.save(update_fields=['estado'])
                    return redirect('gastronomia:pedido_salon', pk=pk)
            elif accion == 'enviar':
                for estacion in EstacionPreparacion.values:
                    pendientes = pedido.lineas.filter(estacion=estacion, comanda__isnull=True)
                    if pendientes.exists():
                        comanda = ComandaSalon.objects.create(pedido=pedido, estacion=estacion)
                        pendientes.update(comanda=comanda)
                return redirect('gastronomia:pedido_salon', pk=pk)
            elif accion == 'cuenta' and pedido.lineas.exists():
                pedido.estado = PedidoSalon.Estado.CUENTA
                pedido.save(update_fields=['estado'])
                return redirect('gastronomia:plano')
            elif accion == 'cancelar' and administrar:
                pedido.estado = PedidoSalon.Estado.CANCELADO
                pedido.save(update_fields=['estado'])
                return redirect('gastronomia:plano')
        lineas = list(pedido.lineas.order_by('pk'))
    return render(request, 'gastronomia/pedido_salon.html', {
        'pedido': pedido, 'lineas': lineas, 'form': form, 'administrar': administrar,
        'total': sum(linea.subtotal for linea in lineas),
        'pendientes': any(linea.comanda_id is None for linea in lineas),
    })


@login_required
@requiere_modulo('gastronomia')
@require_http_methods(['GET', 'POST'])
def estacion(request, codigo):
    empresa = empresa_autorizada(request, 'gastronomia.panel')
    comandas = ComandaSalon.objects.filter(
        pedido__empresa=empresa, pedido__estado__in=ESTADOS_ACTIVOS, estacion=codigo,
    )
    if codigo not in EstacionPreparacion.values:
        raise PermissionDenied
    if request.method == 'POST':
        empresa_autorizada(request, 'gastronomia.configurar')
        comanda = get_object_or_404(comandas, pk=request.POST.get('comanda'))
        comandas.filter(pk=comanda.pk, lista__isnull=True).update(lista=timezone.now())
        return redirect('gastronomia:estacion', codigo=codigo)
    return render(request, 'gastronomia/estacion.html', {
        'estacion': EstacionPreparacion(codigo).label,
        'comandas': comandas.filter(lista__isnull=True).select_related('pedido__mesa').prefetch_related('lineas'),
        'administrar': tiene_permiso(request, 'gastronomia.configurar'),
    })


@login_required
@requiere_modulo('gastronomia')
@require_safe
def ticket_comanda(request, pk):
    empresa = empresa_autorizada(request, 'gastronomia.panel')
    comanda = get_object_or_404(ComandaSalon.objects.select_related('pedido__mesa'), pk=pk, pedido__empresa=empresa)
    return render(request, 'gastronomia/ticket_comanda.html', {'comanda': comanda})

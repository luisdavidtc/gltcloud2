from decimal import Decimal

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Max, Prefetch, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_http_methods, require_safe
from django import forms
from django.contrib.auth import get_user_model

from core.modulos import requiere_modulo
from platform_admin.models import RegistroAuditoria
from security.privilegios import tiene_permiso
from tenants.models import Empresa

from .menu import platos_de
from .models import (
    AvisoMesaQR, ComandaSalon, ConfiguracionMenuDigital, ConfiguracionSalon, EstacionPreparacion,
    LineaSalon, MesaSalon, PedidoSalon, ZonaSalon,
)
from .views import empresa_autorizada

ABIERTOS = (PedidoSalon.Estado.ABIERTO, PedidoSalon.Estado.CUENTA)


class ZonaForm(forms.ModelForm):
    class Meta:
        model = ZonaSalon
        fields = ('nombre', 'activa')


class MesaForm(forms.ModelForm):
    capacidad = forms.IntegerField(min_value=1, max_value=99)

    class Meta:
        model = MesaSalon
        fields = ('zona', 'nombre', 'capacidad', 'activa', 'mesero_asignado')

    def __init__(self, *args, empresa, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['zona'].queryset = ZonaSalon.objects.filter(empresa=empresa, activa=True)
        self.fields['mesero_asignado'].queryset = get_user_model().objects.filter(
            empresa=empresa, is_active=True, is_superuser=False,
        ).order_by('first_name', 'username')


class MenuDigitalForm(forms.ModelForm):
    max_unidades_por_persona = forms.IntegerField(min_value=1, max_value=12, initial=4)
    max_pedidos_sin_confirmar = forms.IntegerField(min_value=1, max_value=5, initial=2)
    alerta_confirmacion_segundos = forms.IntegerField(min_value=30, max_value=3600, initial=300)

    class Meta:
        model = ConfiguracionMenuDigital
        fields = ('activo', 'max_unidades_por_persona', 'max_pedidos_sin_confirmar',
                  'alerta_confirmacion_segundos', 'mensaje_bienvenida')
        widgets = {'mensaje_bienvenida': forms.Textarea(attrs={'rows': 2})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            field.widget.attrs['class'] = 'form-control' if not isinstance(field.widget, forms.CheckboxInput) else 'form-check-input'


class AbrirForm(forms.Form):
    comensales = forms.IntegerField(min_value=1, max_value=99, initial=1)


class PlatoSalonSelect(forms.Select):
    def create_option(self, name, value, label, selected, index, subindex=None, attrs=None):
        opcion = super().create_option(name, value, label, selected, index, subindex, attrs)
        if getattr(value, 'instance', None) is not None:
            producto = value.instance.producto_empresa.producto
            opcion['attrs']['data-categoria'] = producto.categoria_id
        return opcion


class LineaForm(forms.Form):
    plato = forms.ModelChoiceField(queryset=None, widget=PlatoSalonSelect)
    cantidad = forms.IntegerField(min_value=1, max_value=99, initial=1)
    indicaciones = forms.CharField(label='Nota para preparación', required=False, max_length=250)

    def __init__(self, *args, empresa, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['plato'].queryset = platos_de(empresa).filter(
            visible=True, producto_empresa__activo=True,
        ).select_related('producto_empresa__producto__categoria')
        self.fields['plato'].label_from_instance = lambda plato: plato.producto_empresa.producto.nombre


class CambioForm(forms.Form):
    mesa = forms.ModelChoiceField(queryset=None, label='Mesa de destino')
    tipo_cambio = forms.ChoiceField(label='Operación', choices=(('mover', 'Mover cuenta'), ('unir', 'Unir cuentas'), ('separar', 'Separar líneas')))
    lineas = forms.ModelMultipleChoiceField(queryset=LineaSalon.objects.none(), required=False,
                                          widget=forms.CheckboxSelectMultiple)

    def __init__(self, *args, pedido, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['mesa'].queryset = MesaSalon.objects.filter(
            zona__empresa=pedido.empresa, zona__activa=True, activa=True, por_limpiar=False,
        ).exclude(pk=pedido.mesa_id).select_related('zona')
        self.fields['lineas'].queryset = pedido.lineas.filter(anulada__isnull=True, comanda__isnull=True, venta__isnull=True).order_by('pk')
        self.fields['lineas'].label_from_instance = lambda linea: f'{linea.cantidad} × {linea.nombre}'


class AnularForm(forms.Form):
    motivo = forms.CharField(max_length=200, required=False)


def auditar(request, pedido, accion, **datos):
    RegistroAuditoria.objects.create(
        empresa=pedido.empresa, usuario=request.user, accion=accion,
        modelo='gastronomia.PedidoSalon', objeto_id=str(pedido.pk), valor_nuevo=datos,
    )


def empresa_salon(request):
    empresa = empresa_autorizada(request, 'gastronomia.panel')
    if not ConfiguracionSalon.objects.filter(empresa=empresa, activo=True).exists():
        raise PermissionDenied('El salón no está habilitado en este local.')
    return empresa


def bloquear_empresa(empresa, *, exigir_salon=True):
    # Orden de bloqueo único para alta, movimiento, unión, envío y anulación.
    Empresa.objects.select_for_update().get(pk=empresa.pk)
    if exigir_salon and not ConfiguracionSalon.objects.filter(empresa=empresa, activo=True).exists():
        raise PermissionDenied('El salón no está habilitado en este local.')


def pedido_autorizado(request, empresa, pk, *, bloqueo=False):
    pedidos = PedidoSalon.objects.filter(empresa=empresa, estado__in=ABIERTOS)
    configurar = tiene_permiso(request, 'gastronomia.configurar')
    rol = getattr(request, 'rol_en_empresa', None) or request.user.role
    if not configurar and rol != request.user.Roles.CAJERO:
        pedidos = pedidos.filter(
            Q(mesero=request.user)
            | Q(origen_qr=True, mesa__mesero_asignado=request.user)
            | Q(origen_qr=True, mesa__mesero_asignado__isnull=True)
        )
    pedido = get_object_or_404(pedidos.select_for_update() if bloqueo else pedidos, pk=pk)
    if request.method == 'POST' and not configurar and pedido.mesero_id != request.user.pk \
            and not (pedido.origen_qr and (pedido.mesa.mesero_asignado_id in (None, request.user.pk))):
        raise PermissionDenied('Solo puedes modificar las cuentas que atiendes.')
    if request.method == 'POST' and pedido.cobro_hasta and pedido.cobro_hasta > timezone.now():
        raise PermissionDenied('La cuenta está bloqueada mientras se realiza el cobro.')
    if pedido.cobro_hasta and pedido.cobro_hasta <= timezone.now():
        pedido.cobro_usuario = None
        pedido.cobro_hasta = None
        pedido.cobro_token = ''
        pedido.save(update_fields=('cobro_usuario', 'cobro_hasta', 'cobro_token'))
    return pedido


def nombre_mesa(mesa):
    return f'{mesa.zona.nombre} · {mesa.nombre}'


@login_required
@requiere_modulo('gastronomia')
@require_http_methods(['GET', 'POST'])
def configurar_salon(request):
    empresa = empresa_autorizada(request, 'gastronomia.configurar')
    zonas = ZonaSalon.objects.filter(empresa=empresa)
    mesas = MesaSalon.objects.filter(zona__empresa=empresa).select_related('zona')
    config = ConfiguracionSalon.objects.filter(empresa=empresa).first()
    menu_config, _ = ConfiguracionMenuDigital.objects.get_or_create(empresa=empresa)
    accion = request.POST.get('accion')
    zona = get_object_or_404(zonas, pk=request.POST.get('pk')) if accion == 'zona' and request.POST.get('pk') else None
    mesa = get_object_or_404(mesas, pk=request.POST.get('pk')) if accion == 'mesa' and request.POST.get('pk') else None
    zona_form = ZonaForm(request.POST if accion == 'zona' else None, instance=zona)
    mesa_form = MesaForm(request.POST if accion == 'mesa' else None, instance=mesa, empresa=empresa)
    menu_form = MenuDigitalForm(request.POST if accion == 'menu_digital' else None, instance=menu_config)
    if request.method == 'POST':
        with transaction.atomic():
            bloquear_empresa(empresa, exigir_salon=False)
            abiertos = PedidoSalon.objects.filter(empresa=empresa, estado__in=ABIERTOS)
            if accion == 'menu_digital' and menu_form.is_valid():
                nuevo = menu_form.save(commit=False)
                if nuevo.activo and not ConfiguracionSalon.objects.filter(empresa=empresa, activo=True).exists():
                    menu_form.add_error('activo', 'Habilita el salón antes de activar los códigos QR de mesa.')
                else:
                    nuevo.empresa = empresa
                    nuevo.save()
                    RegistroAuditoria.objects.create(
                        empresa=empresa, usuario=request.user, accion='Configuró el menú digital QR',
                        modelo='gastronomia.ConfiguracionMenuDigital', objeto_id=str(nuevo.pk),
                        valor_nuevo={
                            'activo': nuevo.activo, 'max_unidades_por_persona': nuevo.max_unidades_por_persona,
                            'max_pedidos_sin_confirmar': nuevo.max_pedidos_sin_confirmar,
                            'alerta_confirmacion_segundos': nuevo.alerta_confirmacion_segundos,
                        },
                    )
                    messages.success(request, 'Configuración del menú digital guardada.')
                    return redirect('gastronomia:configurar_salon')
            elif accion == 'qr_regenerar':
                mesa_qr = get_object_or_404(mesas, pk=request.POST.get('mesa'))
                from .menu_publico import regenerar_token_mesa
                regenerar_token_mesa(request, mesa_qr)
                messages.success(request, f'Código QR de {mesa_qr.nombre} regenerado. El anterior dejó de funcionar.')
                return redirect('gastronomia:configurar_salon')
            elif accion == 'config':
                activo = request.POST.get('activo') == '1'
                if not activo and abiertos.exists():
                    messages.error(request, 'Resuelve las cuentas abiertas antes de desactivar el salón.')
                else:
                    ConfiguracionSalon.objects.update_or_create(empresa=empresa, defaults={'activo': activo})
                    return redirect('gastronomia:configurar_salon')
            elif accion == 'zona' and zona_form.is_valid():
                datos = zona_form.cleaned_data
                if zonas.filter(nombre=datos['nombre']).exclude(pk=zona.pk if zona else None).exists():
                    zona_form.add_error('nombre', 'Ya existe una zona con ese nombre.')
                elif zona and not datos['activa'] and abiertos.filter(mesa__zona=zona).exists():
                    zona_form.add_error('activa', 'La zona todavía tiene cuentas abiertas.')
                else:
                    registro = zona_form.save(commit=False)
                    registro.empresa = empresa
                    registro.save()
                    return redirect('gastronomia:configurar_salon')
            elif accion == 'mesa' and mesa_form.is_valid():
                datos = mesa_form.cleaned_data
                if mesas.filter(zona=datos['zona'], nombre=datos['nombre']).exclude(pk=mesa.pk if mesa else None).exists():
                    mesa_form.add_error('nombre', 'Ya existe una mesa con ese nombre en la zona.')
                elif mesa and abiertos.filter(mesa=mesa).exists() and (not datos['activa'] or mesa.zona_id != datos['zona'].pk):
                    mesa_form.add_error(None, 'Resuelve la cuenta antes de mover o desactivar la mesa.')
                else:
                    mesa_form.save()
                    return redirect('gastronomia:configurar_salon')
    elif request.GET.get('mesa'):
        mesa_form = MesaForm(instance=get_object_or_404(mesas, pk=request.GET['mesa']), empresa=empresa)
    elif request.GET.get('zona'):
        zona_form = ZonaForm(instance=get_object_or_404(zonas, pk=request.GET['zona']))
    return render(request, 'gastronomia/configurar_salon.html', {
        'config': config, 'zonas': zonas, 'mesas': mesas, 'zona_form': zona_form, 'mesa_form': mesa_form,
        'menu_config': menu_config, 'menu_form': menu_form,
    })


@login_required
@requiere_modulo('gastronomia')
@require_safe
def tablero_salon(request, zona_id=None):
    empresa = empresa_salon(request)
    zonas = ZonaSalon.objects.filter(empresa=empresa, activa=True)
    zona = get_object_or_404(zonas, pk=zona_id) if zona_id else zonas.first()
    solicitudes = PedidoSalon.objects.filter(empresa=empresa, estado__in=ABIERTOS).select_related('mesero').prefetch_related('lineas')
    mesas = zona.mesas.filter(activa=True).prefetch_related(
        Prefetch('pedidos', queryset=solicitudes, to_attr='cuentas_activas'),
    ) if zona else []
    administrar = tiene_permiso(request, 'gastronomia.configurar')
    tarjetas = []
    for mesa in mesas:
        cuentas = sorted(mesa.cuentas_activas, key=lambda p: (p.origen_qr, p.pk))
        pedido = cuentas[0] if cuentas else None
        rol = getattr(request, 'rol_en_empresa', None) or request.user.role
        puede_ver_qr = (administrar or rol == request.user.Roles.CAJERO
                        or mesa.mesero_asignado_id in (None, request.user.pk))
        pedidos_visibles = [p for p in cuentas if administrar or p.mesero_id == request.user.pk
                            or (p.origen_qr and puede_ver_qr)]
        visible = bool(pedidos_visibles)
        detalles_qr = [{
            'pedido': p, 'total': sum(linea.subtotal for linea in p.lineas.all() if not linea.anulada),
            'minutos': max(0, int((timezone.now() - p.creado).total_seconds() / 60)),
            'pendientes_qr': p.lineas.filter(estado_qr=LineaSalon.EstadoQR.PENDIENTE).count(),
        } for p in pedidos_visibles]
        tarjetas.append({
            'mesa': mesa, 'pedido': pedido, 'pedidos': detalles_qr, 'visible': visible,
            'estado': pedido.estado if pedido else ('limpiar' if mesa.por_limpiar else 'libre'),
            'total': sum(linea.subtotal for linea in pedido.lineas.all() if not linea.anulada) if visible else None,
            'minutos': max(0, int((timezone.now() - pedido.creado).total_seconds() / 60)) if pedido else None,
        })
    seleccionado = None
    if request.GET.get('cuenta'):
        seleccionado = pedido_autorizado(request, empresa, request.GET['cuenta'])
    return render(request, 'gastronomia/operacion_salon.html', {
        'zonas': zonas, 'zona': zona, 'tarjetas': tarjetas, 'administrar': administrar,
        'ocupadas': sum(bool(t['pedido']) for t in tarjetas), 'seleccionado': seleccionado,
        'detalle': contexto_pedido(seleccionado, empresa) if seleccionado else None,
    })


def contexto_pedido(pedido, empresa):
    lineas = list(pedido.lineas.order_by('pk'))
    vigentes = [linea for linea in lineas if not linea.anulada]
    form = LineaForm(empresa=empresa)
    categorias = form.fields['plato'].queryset.order_by('producto_empresa__producto__categoria__nombre')        .values_list('producto_empresa__producto__categoria_id', 'producto_empresa__producto__categoria__nombre').distinct()
    return {
        'pedido': pedido, 'lineas': lineas, 'form': form, 'categorias': categorias,
        'cambio': CambioForm(pedido=pedido), 'subtotal': sum(linea.subtotal for linea in vigentes),
        'pendientes': any(not linea.comanda_id for linea in vigentes),
    }


@login_required
@requiere_modulo('gastronomia')
@require_http_methods(['GET', 'POST'])
def abrir_mesa_salon(request, pk):
    empresa = empresa_salon(request)
    mesa = get_object_or_404(MesaSalon, pk=pk, zona__empresa=empresa, zona__activa=True, activa=True)
    form = AbrirForm(request.POST if request.method == 'POST' else None)
    if request.method == 'POST' and form.is_valid():
        with transaction.atomic():
            bloquear_empresa(empresa)
            mesa = get_object_or_404(MesaSalon.objects.select_for_update(of=('self',)), pk=pk, zona__empresa=empresa,
                                    zona__activa=True, activa=True)
            if mesa.por_limpiar:
                form.add_error(None, 'La mesa debe marcarse como limpia antes de abrir una cuenta.')
            else:
                pedido, creado = PedidoSalon.objects.filter(estado__in=ABIERTOS, origen_qr=False).get_or_create(
                    empresa=empresa, mesa=mesa,
                    defaults={'mesero': request.user, 'comensales': form.cleaned_data['comensales']},
                )
                if creado:
                    auditar(request, pedido, 'Abrió cuenta de salón', mesa=mesa.pk, comensales=pedido.comensales)
                return redirect('gastronomia:cuenta_salon', pk=pedido.pk)
    return render(request, 'gastronomia/abrir_salon.html', {'mesa': mesa, 'form': form})


def cambio_cuenta(request, pedido, form):
    datos = form.cleaned_data
    destino = datos['mesa']
    otro = PedidoSalon.objects.filter(empresa=pedido.empresa, mesa=destino, estado__in=ABIERTOS).first()
    accion = datos['tipo_cambio']
    if accion in ('mover', 'separar') and otro:
        raise ValueError('Selecciona una mesa libre.')
    if accion == 'unir' and otro is None:
        raise ValueError('Selecciona una mesa con cuenta abierta.')
    if accion == 'unir' and (pedido.lineas.filter(venta__isnull=False).exists()
                             or otro.lineas.filter(venta__isnull=False).exists()):
        raise ValueError('Las cuentas que ya tienen cobros registrados no se pueden unir.')
    origen = pedido.mesa
    if accion == 'mover':
        pedido.mesa = destino
        pedido.save(update_fields=['mesa'])
    elif accion == 'separar':
        elegidas = list(datos['lineas'].values_list('pk', flat=True))
        pendientes = pedido.lineas.filter(anulada__isnull=True, comanda__isnull=True, venta__isnull=True)
        if not elegidas or len(elegidas) != pendientes.filter(pk__in=elegidas).count():
            raise ValueError('Selecciona al menos una línea pendiente de esta cuenta.')
        nuevo = PedidoSalon.objects.create(empresa=pedido.empresa, mesa=destino, mesero=pedido.mesero)
        pendientes.filter(pk__in=elegidas).update(pedido=nuevo)
        auditar(request, nuevo, 'Recibió líneas de otra cuenta', origen=pedido.pk, lineas=elegidas)
    else:
        lineas = list(pedido.lineas.values_list('pk', flat=True))
        pedido.lineas.update(pedido=otro)
        otro.comensales += pedido.comensales
        otro.save(update_fields=['comensales'])
        pedido.estado = PedidoSalon.Estado.UNIDO
        pedido.cerrado = timezone.now()
        pedido.save(update_fields=['estado', 'cerrado'])
        auditar(request, otro, 'Recibió cuenta unida', origen=pedido.pk, lineas=lineas)
    if accion != 'separar':
        origen.por_limpiar = True
        origen.save(update_fields=['por_limpiar'])
    auditar(request, pedido, f'Cambió cuenta de salón ({accion})', origen=origen.pk, destino=destino.pk)
    return otro if accion == 'unir' else pedido


def enviar_comandas(request, pedido, solo_lineas=None):
    """Envía las líneas nuevas usando las estaciones y rondas del salón."""
    pendientes = pedido.lineas.filter(
        comanda__isnull=True, anulada__isnull=True, venta__isnull=True,
        estado_qr=LineaSalon.EstadoQR.CONFIRMADA,
    )
    if solo_lineas is not None:
        pendientes = pendientes.filter(pk__in=solo_lineas)
    ronda = (pedido.comandas.aggregate(ultima=Max('ronda'))['ultima'] or 0) + 1
    creadas = 0
    for estacion in EstacionPreparacion.values:
        lineas = pendientes.filter(estacion=estacion)
        if lineas.exists():
            comanda = ComandaSalon.objects.create(
                pedido=pedido, estacion=estacion, ronda=ronda, mesero=request.user,
            )
            lineas.update(comanda=comanda)
            auditar(request, pedido, 'Envió comanda a estación', comanda=comanda.pk, ronda=ronda)
            creadas += 1
    return creadas


@login_required
@requiere_modulo('gastronomia')
@require_http_methods(['GET', 'POST'])
def cuenta_salon(request, pk):
    empresa = empresa_salon(request)
    error = None
    if request.method == 'POST':
        with transaction.atomic():
            bloquear_empresa(empresa)
            pedido = pedido_autorizado(request, empresa, pk, bloqueo=True)
            accion = request.POST.get('accion')
            form = LineaForm(request.POST, empresa=empresa)
            cambio = CambioForm(request.POST, pedido=pedido)
            if accion == 'agregar' and form.is_valid():
                datos = form.cleaned_data
                plato = datos['plato']
                producto = plato.producto_empresa
                linea = LineaSalon.objects.create(
                    pedido=pedido, plato=plato, nombre=producto.producto.nombre, precio=producto.precio_venta,
                    estacion=plato.estacion, cantidad=datos['cantidad'], indicaciones=datos['indicaciones'],
                )
                auditar(request, pedido, 'Agregó línea a la cuenta', linea=linea.pk, cantidad=linea.cantidad)
                return redirect('gastronomia:cuenta_salon', pk=pk)
            if accion == 'enviar':
                enviar_comandas(request, pedido)
                return redirect('gastronomia:cuenta_salon', pk=pk)
            if accion == 'anular':
                anular = AnularForm(request.POST)
                if anular.is_valid():
                    linea = get_object_or_404(pedido.lineas.filter(anulada__isnull=True, venta__isnull=True), pk=request.POST.get('linea'))
                    motivo = anular.cleaned_data['motivo']
                    if linea.comanda_id:
                        empresa_autorizada(request, 'gastronomia.configurar')
                        if not motivo:
                            error = 'Indica el motivo para anular una línea ya enviada.'
                    if not error:
                        linea.anulada = timezone.now()
                        linea.motivo_anulacion = motivo
                        linea.anulada_por = request.user
                        linea.save(update_fields=['anulada', 'motivo_anulacion', 'anulada_por'])
                        auditar(request, pedido, 'Anuló línea de la cuenta', linea=linea.pk, motivo=motivo)
                        return redirect('gastronomia:cuenta_salon', pk=pk)
            if accion == 'cambiar':
                empresa_autorizada(request, 'gastronomia.configurar')
                if cambio.is_valid():
                    try:
                        resultado = cambio_cuenta(request, pedido, cambio)
                    except ValueError as exc:
                        error = str(exc)
                    else:
                        return redirect('gastronomia:cuenta_salon', pk=resultado.pk)
            if accion == 'precuenta':
                pedido.estado = PedidoSalon.Estado.CUENTA
                pedido.save(update_fields=['estado'])
                auditar(request, pedido, 'Solicitó impresión de precuenta')
                return redirect('gastronomia:precuenta_salon', pk=pk)
            if accion == 'cerrar_vacia' and not pedido.lineas.filter(anulada__isnull=True).exists():
                empresa_autorizada(request, 'gastronomia.configurar')
                pedido.estado = PedidoSalon.Estado.CANCELADO
                pedido.cerrado = timezone.now()
                pedido.save(update_fields=['estado', 'cerrado'])
                pedido.mesa.por_limpiar = True
                pedido.mesa.save(update_fields=['por_limpiar'])
                auditar(request, pedido, 'Cerró cuenta sin consumo')
                return redirect('gastronomia:tablero_salon')
        contexto = contexto_pedido(pedido, empresa)
        if accion == 'agregar':
            contexto['form'] = form
        if accion == 'cambiar':
            contexto['cambio'] = cambio
    else:
        pedido = pedido_autorizado(request, empresa, pk)
        contexto = contexto_pedido(pedido, empresa)
    from .cobro_salon import puede_cobrar_cuenta
    contexto['puede_cobrar_cuenta'] = puede_cobrar_cuenta(request, empresa)
    contexto['bloqueado_cobro'] = bool(
        pedido.cobro_hasta and pedido.cobro_hasta > timezone.now()
        and pedido.cobro_usuario_id != request.user.pk
    )
    return render(request, 'gastronomia/cuenta_salon.html', {**contexto, 'error': error})


@login_required
@requiere_modulo('gastronomia')
@require_http_methods(['POST'])
@transaction.atomic
def mesa_limpia(request, pk):
    empresa = empresa_salon(request)
    empresa_autorizada(request, 'gastronomia.configurar')
    bloquear_empresa(empresa)
    mesa = get_object_or_404(MesaSalon.objects.select_for_update(of=('self',)), pk=pk, zona__empresa=empresa)
    if not mesa.pedidos.filter(estado__in=ABIERTOS).exists():
        mesa.por_limpiar = False
        mesa.save(update_fields=['por_limpiar'])
    return redirect('gastronomia:zona_salon', zona_id=mesa.zona_id)


@login_required
@requiere_modulo('gastronomia')
@require_safe
def precuenta_salon(request, pk):
    empresa = empresa_salon(request)
    pedido = pedido_autorizado(request, empresa, pk)
    return render(request, 'gastronomia/precuenta_salon.html', contexto_pedido(pedido, empresa))


@login_required
@requiere_modulo('gastronomia')
@require_safe
def comandas_salon(request, estacion):
    empresa = empresa_salon(request)
    if estacion not in EstacionPreparacion.values:
        raise PermissionDenied
    comandas = ComandaSalon.objects.filter(
        pedido__empresa=empresa, estacion=estacion, creada__date=timezone.localdate(),
    ).select_related('pedido__mesa', 'mesero').prefetch_related('lineas').order_by('-pk')
    qr_pendientes = LineaSalon.objects.filter(
        pedido__empresa=empresa, pedido__estado__in=ABIERTOS, estacion=estacion,
        estado_qr=LineaSalon.EstadoQR.PENDIENTE, anulada__isnull=True,
    ).select_related('pedido__mesa', 'cliente_qr').order_by('creada', 'pk')
    user = request.user
    rol = getattr(request, 'rol_en_empresa', None) or user.role
    if not tiene_permiso(request, 'gastronomia.configurar') and rol != user.Roles.CAJERO:
        qr_pendientes = qr_pendientes.filter(
            Q(pedido__mesa__mesero_asignado=user)
            | Q(pedido__mesa__mesero_asignado__isnull=True),
        )
    return render(request, 'gastronomia/comandas_salon.html', {
        'estacion': EstacionPreparacion(estacion).label, 'comandas': comandas,
        'qr_pendientes': qr_pendientes,
    })


@login_required
@requiere_modulo('gastronomia')
@require_safe
def ticket_salon(request, pk):
    empresa = empresa_salon(request)
    comanda = get_object_or_404(ComandaSalon.objects.select_related('pedido__mesa', 'mesero'), pk=pk, pedido__empresa=empresa)
    return render(request, 'gastronomia/ticket_salon.html', {'comanda': comanda})

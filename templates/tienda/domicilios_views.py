import json
from io import BytesIO
from urllib.parse import urlencode

from PIL import Image, ImageOps, UnidentifiedImageError
from django import forms
from django.conf import settings
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db import IntegrityError, transaction
from django.db.models import Avg, Case, Exists, F, OuterRef, Prefetch, Subquery, Value, When
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_http_methods, require_POST

from accounts.decorators import rol_efectivo
from core.modulos import requiere_modulo
from security.privilegios import tiene_permiso
from sales.documentos import normalizar_telefono

from . import domicilios_geo as geo
from . import domicilios_services as servicios
from .domicilios_models import ConfiguracionDomicilios, DireccionRecogida, Domiciliario, EventoDomicilio, OperacionDomicilio, ServicioDomicilio
from .models import PedidoOnline


def _despachador(request, *, admin=False):
    roles = ('admin',) if admin else ('admin', 'gerente', 'vendedor')
    empresa = getattr(request, 'empresa', None)
    permiso = 'tienda.ajustes' if admin else 'tienda.panel'
    if not empresa or (not request.user.is_superuser and (
            rol_efectivo(request) not in roles or not tiene_permiso(request, permiso))):
        raise PermissionDenied
    return empresa


def _domiciliario(request):
    empresa = getattr(request, 'empresa', None)
    if not empresa or request.user.role != 'domiciliario' or request.user.empresa_id != empresa.pk:
        raise PermissionDenied
    return get_object_or_404(Domiciliario, empresa=empresa, usuario=request.user, activo=True)


def enlace(request):
    origen = getattr(settings, 'DOMICILIOS_BASE_URL', '').rstrip('/')
    return (lambda ruta: f'{origen}{ruta}') if origen.startswith('https://') else request.build_absolute_uri


def _mapa(origen, destino, latitud, longitud):
    punto = f'{latitud},{longitud}' if latitud is not None and longitud is not None else destino
    datos = {'ruta': 'https://www.openstreetmap.org/search?' + urlencode({'query': punto})}
    if latitud is not None and longitud is not None:
        lat, lon = float(latitud), float(longitud)
        bbox = ','.join(map(str, [max(-180, lon - .006), max(-90, lat - .006),
                                  min(180, lon + .006), min(90, lat + .006)]))
        datos['vista'] = 'https://www.openstreetmap.org/export/embed.html?' + urlencode(
            {'bbox': bbox, 'layer': 'mapnik', 'marker': punto},
        )
        datos['ruta'] = f'https://www.openstreetmap.org/?mlat={lat}&mlon={lon}#map=17/{lat}/{lon}'
    return datos


def _mapas(pedido, config):
    origen = f'{config.direccion}, {config.ciudad}'
    destino = ', '.join(filter(None, [pedido.direccion_entrega, pedido.barrio_entrega, pedido.ciudad_entrega]))
    origen_mapa = f'{config.latitud},{config.longitud}' if config.latitud is not None else origen
    return {
        'origen': origen, 'destino': destino,
        'mapa_origen': _mapa(origen_mapa, origen, config.latitud, config.longitud),
        'mapa_destino': _mapa(origen_mapa, destino, pedido.latitud_entrega, pedido.longitud_entrega),
    }


class CamposGLT:
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for campo in self.fields.values():
            widget = campo.widget
            if isinstance(widget, forms.CheckboxInput):
                widget.attrs.setdefault('class', 'form-check-input')
            elif isinstance(widget, forms.Select):
                widget.attrs.setdefault('class', 'form-select')
            else:
                widget.attrs.setdefault('class', 'form-control')


def _eventos():
    return EventoDomicilio.objects.defer('foto').select_related('usuario').annotate(
        tiene_foto=Case(When(foto__isnull=False, then=Value(True)), default=Value(False)),
    ).order_by('creado','pk')


CIUDADES_PRINCIPALES = (
    'Bogotá', 'Medellín', 'Cali', 'Barranquilla', 'Cartagena', 'Bucaramanga',
    'Cúcuta', 'Pereira', 'Santa Marta', 'Ibagué', 'Manizales', 'Pasto',
    'Villavicencio', 'Neiva', 'Montería', 'Valledupar', 'Armenia', 'Sincelejo',
    'Popayán', 'Tunja', 'Riohacha', 'Quibdó', 'Florencia', 'Yopal',
    'Arauca', 'Mocoa', 'Leticia', 'San Andrés', 'San José del Guaviare',
    'Inírida', 'Mitú', 'Puerto Carreño', 'Soacha', 'Bello', 'Palmira',
    'Buenaventura', 'Dosquebradas', 'Envigado', 'Itagüí', 'Rionegro',
)


def abreviar_direccion(valor):
    import re

    equivalencias = {
        'avenida carrera':'AK', 'avenida calle':'AC', 'carrera':'CR', 'calle':'CL',
        'avenida':'AV', 'transversal':'TV', 'diagonal':'DG', 'circular':'CQ',
        'autopista':'AUT', 'carretera':'CT', 'kilometro':'KM', 'kilómetro':'KM',
        'apartamento':'AP', 'interior':'IN', 'bloque':'BL', 'torre':'TO',
        'piso':'PI', 'local':'LC', 'oficina':'OF', 'manzana':'MZ', 'lote':'LT',
        'casa':'CA', 'barrio':'BR', 'urbanizacion':'UR', 'urbanización':'UR',
        'conjunto':'CONJ', 'edificio':'ED', 'vereda':'VDA',
    }
    patron = r'\b(?:' + '|'.join(re.escape(k).replace(r'\ ', r'\s+') for k in equivalencias) + r')\b'
    texto = re.sub(patron, lambda m: equivalencias[' '.join(m.group().casefold().split())],
                   valor, flags=re.IGNORECASE)
    return ' '.join(texto.replace('#', ' ').split())


class ConfigForm(CamposGLT, forms.ModelForm):
    """Configuración general: radio, notificaciones, PIN, condiciones."""

    radio_km = forms.DecimalField(
        label='Radio de cobertura (km)',
        min_value=1,
        max_value=100,
        max_digits=6,
        decimal_places=2,
        help_text='Distancia máxima desde la dirección de recogida. Si el cliente está más lejos, no se permite el envío.',
    )

    class Meta:
        model = ConfiguracionDomicilios
        fields = (
            'activo', 'radio_km', 'correo', 'whatsapp',
            'condiciones', 'exigir_pin_entrega',
        )

    def __init__(self, *args, empresa=None, **kwargs):
        self.empresa = empresa
        super().__init__(*args, **kwargs)

    def clean(self):
        datos = super().clean()
        if datos.get('activo') and self.empresa is not None:
            config = self.instance if self.instance.pk else None
            # Checklist mínimo para activar
            tiene_direccion = (
                DireccionRecogida.objects.filter(
                    configuracion=config, activa=True,
                ).exists()
                if config and config.pk else False
            )
            tiene_repartidor = Domiciliario.objects.filter(
                empresa=self.empresa, activo=True, usuario__is_active=True,
            ).exists()
            pendientes = []
            if not tiene_direccion:
                pendientes.append('al menos una dirección de recogida activa')
            if not tiene_repartidor:
                pendientes.append('al menos un domiciliario activo')
            if pendientes:
                raise forms.ValidationError(
                    'Para activar Domicilios falta: ' + '; '.join(pendientes) + '. '
                    'Guarda sin activar, completa esos pasos y vuelve a activar.'
                )
        return datos


class DireccionForm(CamposGLT, forms.ModelForm):
    """Alta / edición de una dirección de recogida."""

    latitud = forms.DecimalField(
        min_value=-90, max_value=90, decimal_places=6, widget=forms.HiddenInput,
    )
    longitud = forms.DecimalField(
        min_value=-180, max_value=180, decimal_places=6, widget=forms.HiddenInput,
    )

    class Meta:
        model = DireccionRecogida
        fields = (
            'nombre', 'ciudad', 'direccion', 'latitud', 'longitud',
            'activa', 'es_principal',
        )

    def __init__(self, *args, configuracion=None, **kwargs):
        self.configuracion = configuracion
        super().__init__(*args, **kwargs)
        self.fields['ciudad'].widget = forms.Select(
            choices=[('', 'Selecciona una ciudad')] + [(n, n) for n in sorted(CIUDADES_PRINCIPALES)],
        )
        if self.instance.pk and self.instance.ciudad:
            ciudad = self.instance.ciudad
            if ciudad not in CIUDADES_PRINCIPALES:
                self.fields['ciudad'].widget.choices = list(self.fields['ciudad'].widget.choices) + [(ciudad, ciudad)]
            self.initial.setdefault('ciudad', ciudad)

    def clean_direccion(self):
        return abreviar_direccion(self.cleaned_data['direccion'])

    def clean(self):
        datos = super().clean()
        lat, lon = datos.get('latitud'), datos.get('longitud')
        if lat is None or lon is None:
            raise forms.ValidationError('Marca la ubicación de la dirección en el mapa.')
        if not geo.en_colombia(lat, lon):
            raise forms.ValidationError('La ubicación debe estar en Colombia.')
        return datos

    def save(self, commit=True):
        obj = super().save(commit=False)
        obj.configuracion = self.configuracion
        if commit:
            # Si se marca como principal, desmarcar las demás
            if obj.es_principal:
                DireccionRecogida.objects.filter(
                    configuracion=self.configuracion, es_principal=True,
                ).exclude(pk=obj.pk or 0).update(es_principal=False)
            obj.save()
        return obj


class RepartidorForm(CamposGLT, forms.Form):
    """Alta / edición de domiciliario con correo y WhatsApp."""

    nombre = forms.CharField(label='Nombre completo', max_length=150)
    usuario = forms.CharField(label='Usuario', max_length=150)
    correo = forms.EmailField(label='Correo para avisos')
    whatsapp = forms.CharField(
        label='WhatsApp',
        max_length=30,
        help_text='Con indicativo país, ej: 573001234567',
    )
    password = forms.CharField(
        label='Contraseña',
        required=False,
        widget=forms.PasswordInput,
        help_text='Obligatoria al crear. Déjala vacía para no cambiarla al editar.',
    )
    activo = forms.BooleanField(label='Activo', required=False, initial=True)
    disponible = forms.BooleanField(label='Disponible', required=False, initial=True)

    def __init__(self, *args, empresa=None, instance=None, **kwargs):
        self.empresa = empresa
        self.instance = instance
        super().__init__(*args, **kwargs)
        if instance is not None:
            u = instance.usuario
            self.fields['nombre'].initial = u.get_full_name() or u.username
            self.fields['usuario'].initial = u.username
            self.fields['correo'].initial = instance.correo or u.email
            self.fields['whatsapp'].initial = instance.whatsapp
            self.fields['activo'].initial = instance.activo
            self.fields['disponible'].initial = instance.disponible
            self.fields['usuario'].disabled = True

    def clean_usuario(self):
        username = self.cleaned_data['usuario'].strip()
        User = get_user_model()
        qs = User.objects.filter(username=username)
        if self.instance is not None:
            qs = qs.exclude(pk=self.instance.usuario_id)
        if qs.exists():
            raise forms.ValidationError('Ese usuario ya existe.')
        return username

    def clean_whatsapp(self):
        return normalizar_telefono(self.cleaned_data['whatsapp']) or self.cleaned_data['whatsapp']

    def clean_password(self):
        password = self.cleaned_data.get('password') or ''
        if self.instance is None and not password:
            raise forms.ValidationError('Indica una contraseña para el nuevo domiciliario.')
        if password:
            validate_password(password)
        return password

    def save(self):
        User = get_user_model()
        datos = self.cleaned_data
        with transaction.atomic():
            if self.instance is None:
                user = User(
                    username=datos['usuario'],
                    email=datos['correo'],
                    role='domiciliario',
                    empresa=self.empresa,
                )
                user.set_password(datos['password'])
                # Nombre
                partes = datos['nombre'].strip().split(None, 1)
                user.first_name = partes[0]
                user.last_name = partes[1] if len(partes) > 1 else ''
                user.save()
                d = Domiciliario(
                    empresa=self.empresa,
                    usuario=user,
                    correo=datos['correo'],
                    whatsapp=datos['whatsapp'],
                    activo=datos.get('activo', True),
                    disponible=datos.get('disponible', True),
                )
                d.save()
            else:
                d = self.instance
                user = d.usuario
                partes = datos['nombre'].strip().split(None, 1)
                user.first_name = partes[0]
                user.last_name = partes[1] if len(partes) > 1 else ''
                user.email = datos['correo']
                if datos.get('password'):
                    user.set_password(datos['password'])
                user.save()
                d.correo = datos['correo']
                d.whatsapp = datos['whatsapp']
                d.activo = datos.get('activo', True)
                # No permitir "no disponible" si tiene servicio abierto
                if not datos.get('disponible', True):
                    if ServicioDomicilio.objects.filter(domiciliario=d, abierto=True).exists():
                        raise forms.ValidationError(
                            'No puede pasar a no disponible mientras tenga un servicio abierto.'
                        )
                d.disponible = datos.get('disponible', True)
                d.save()
        return d


class EvidenciaForm(CamposGLT, forms.Form):
    estado = forms.ChoiceField(widget=forms.HiddenInput, error_messages={
        'invalid_choice': 'Ese cambio de estado no está disponible.',
        'required': 'Selecciona un paso disponible.',
    })
    nota = forms.CharField(label='Nota', max_length=1000, required=False, widget=forms.Textarea(attrs={'rows': 3}))
    foto = forms.ImageField(label='Foto de la entrega', required=False, widget=forms.ClearableFileInput(
        attrs={'accept': 'image/*', 'capture': 'environment'},
    ))
    latitud = forms.DecimalField(required=False, min_value=-90, max_value=90, decimal_places=6, widget=forms.HiddenInput)
    longitud = forms.DecimalField(required=False, min_value=-180, max_value=180, decimal_places=6, widget=forms.HiddenInput)
    pin = forms.CharField(label='Código de entrega', required=False, widget=forms.PasswordInput(
        attrs={'inputmode': 'numeric', 'autocomplete': 'off', 'maxlength': '4'},
    ))

    def __init__(self, *args, estados, solo_accion=None, requiere_pin=False, **kwargs):
        if solo_accion:
            kwargs.setdefault('auto_id', f'id_{solo_accion}_%s')
        super().__init__(*args, **kwargs)
        if solo_accion:
            E = ServicioDomicilio.Estado
            if solo_accion not in (E.ENTREGADO, E.RECHAZADO):
                self.fields.pop('nota')
            elif solo_accion == E.RECHAZADO:
                self.fields['nota'].required = True
                self.fields['nota'].error_messages['required'] = 'Indica el motivo del rechazo.'
            if solo_accion != E.ENTREGADO:
                self.fields.pop('foto')
            else:
                self.fields['foto'].required = True
                self.fields['foto'].error_messages['required'] = 'Adjunta una foto de la entrega.'
            if solo_accion != E.ENTREGADO or not requiere_pin:
                self.fields.pop('pin')
        self.fields['estado'].choices = [(e, e.label) for e in estados]

    def clean(self):
        datos = super().clean()
        if (datos.get('latitud') is None) != (datos.get('longitud') is None):
            raise forms.ValidationError('Registra ambas coordenadas de la evidencia.')
        foto = datos.get('foto')
        if foto and datos.get('estado') == ServicioDomicilio.Estado.ENTREGADO and datos.get('latitud') is None:
            raise forms.ValidationError(
                'Registra la ubicación de la fotografía. Activa el permiso de ubicación del sitio '
                'en tu navegador y vuelve a pulsar Entregado. Adjunta la foto de nuevo si hace falta.',
            )
        return datos

    def clean_foto(self):
        archivo = self.cleaned_data['foto']
        if not archivo:
            return None
        if archivo.size > 5 * 1024 * 1024:
            raise forms.ValidationError('La foto no puede superar 5 MB.')
        try:
            archivo.seek(0)
            with Image.open(archivo) as foto:
                if foto.width * foto.height > 24_000_000:
                    raise forms.ValidationError('La foto supera la resolución admitida.')
                imagen = ImageOps.exif_transpose(foto).convert('RGB')
                imagen.thumbnail((1600,1600))
                destino = BytesIO()
                imagen.save(destino, format='JPEG', quality=85)
                return destino.getvalue()
        except (OSError, UnidentifiedImageError, Image.DecompressionBombError) as exc:
            raise forms.ValidationError('No se pudo leer la foto.') from exc


@login_required
@requiere_modulo('tienda_online')
@require_http_methods(['GET','HEAD','POST'])
def panel(request):
    """Panel de configuración simplificado: radio, direcciones y domiciliarios."""
    empresa = _despachador(request, admin=True)
    config = ConfiguracionDomicilios.objects.filter(empresa=empresa).first()
    form = ConfigForm(instance=config, empresa=empresa)
    direccion = None
    fdireccion = DireccionForm(configuracion=config)
    frepartidor = RepartidorForm(empresa=empresa)
    domiciliario_edit = None

    if request.method == 'POST':
        accion = request.POST.get('accion')

        if accion == 'config':
            form = ConfigForm(request.POST, instance=config, empresa=empresa)
            if form.is_valid():
                config = form.save(commit=False)
                config.empresa = empresa
                config.save()
                messages.success(request, 'Configuración guardada.')
                return redirect('tienda:domicilios_panel')

        elif accion == 'direccion' and config is not None:
            pk = request.POST.get('direccion_id') or request.GET.get('direccion')
            instancia = None
            if pk:
                instancia = get_object_or_404(DireccionRecogida, pk=pk, configuracion=config)
            fdireccion = DireccionForm(request.POST, instance=instancia, configuracion=config)
            if fdireccion.is_valid():
                d = fdireccion.save()
                OperacionDomicilio.objects.create(
                    empresa=empresa, usuario=request.user,
                    accion='direccion_guardada', objeto_id=d.pk,
                )
                messages.success(request, 'Dirección de recogida guardada.')
                return redirect('tienda:domicilios_panel')

        elif accion == 'eliminar_direccion' and config is not None:
            pk = request.POST.get('direccion_id')
            d = get_object_or_404(DireccionRecogida, pk=pk, configuracion=config)
            if ServicioDomicilio.objects.filter(direccion_recogida=d, abierto=True).exists():
                messages.error(request, 'No se puede eliminar: tiene servicios abiertos.')
            else:
                d.delete()
                messages.success(request, 'Dirección eliminada.')
            return redirect('tienda:domicilios_panel')

        elif accion == 'repartidor':
            pk = request.POST.get('domiciliario_id') or request.GET.get('domiciliario')
            instancia = None
            if pk:
                instancia = get_object_or_404(Domiciliario, pk=pk, empresa=empresa)
            frepartidor = RepartidorForm(request.POST, empresa=empresa, instance=instancia)
            if frepartidor.is_valid():
                try:
                    d = frepartidor.save()
                    OperacionDomicilio.objects.create(
                        empresa=empresa, usuario=request.user,
                        accion='domiciliario_guardado', objeto_id=d.pk,
                    )
                except forms.ValidationError as exc:
                    frepartidor.add_error(None, exc.message)
                else:
                    messages.success(request, 'Domiciliario guardado.')
                    return redirect('tienda:domicilios_panel')

    # GET: cargar edición si viene en querystring
    if request.method == 'GET':
        if request.GET.get('direccion') and config:
            direccion = get_object_or_404(
                DireccionRecogida, pk=request.GET['direccion'], configuracion=config,
            )
            fdireccion = DireccionForm(instance=direccion, configuracion=config)
        if request.GET.get('domiciliario'):
            domiciliario_edit = get_object_or_404(
                Domiciliario, pk=request.GET['domiciliario'], empresa=empresa,
            )
            frepartidor = RepartidorForm(empresa=empresa, instance=domiciliario_edit)

    # Datos para la plantilla
    direcciones = (
        config.direcciones.all() if config else DireccionRecogida.objects.none()
    )
    domiciliarios = Domiciliario.objects.filter(empresa=empresa).select_related('usuario').annotate(
        ocupado=Exists(
            ServicioDomicilio.objects.filter(domiciliario_id=OuterRef('pk'), abierto=True)
        ),
    )
    historial = (
        ServicioDomicilio.objects.filter(pedido__empresa=empresa)
        .select_related('pedido', 'domiciliario__usuario', 'direccion_recogida')
    )
    pagina = Paginator(historial, 25).get_page(request.GET.get('page'))

    # Checklist de activación
    preparacion = [
        {
            'clave': 'direccion',
            'ok': direcciones.filter(activa=True).exists() if config else False,
            'texto': 'Al menos una dirección de recogida activa',
        },
        {
            'clave': 'radio',
            'ok': bool(config and config.radio_km and config.radio_km > 0),
            'texto': 'Radio de cobertura definido',
        },
        {
            'clave': 'repartidores',
            'ok': domiciliarios.filter(activo=True).exists(),
            'texto': 'Al menos un domiciliario activo',
        },
    ]
    preparacion_lista = all(p['ok'] for p in preparacion)

    return render(request, 'tienda/domicilios/panel.html', {
        'form': form,
        'fdireccion': fdireccion,
        'frepartidor': frepartidor,
        'config': config,
        'direcciones': direcciones,
        'direccion_edit': direccion,
        'domiciliarios': domiciliarios,
        'domiciliario_edit': domiciliario_edit,
        'historial': pagina,
        'preparacion': preparacion,
        'preparacion_lista': preparacion_lista,
        'seccion_tienda': 'domicilios',
    })


def alertas(request):
    """Fragmento de «Requiere atención» que el panel consulta cada pocos segundos."""
    empresa = _despachador(request)
    return render(request, 'tienda/domicilios/_alertas.html', {'alertas': servicios.alertas(empresa)})


@login_required
@requiere_modulo('tienda_online')
@require_http_methods(['GET','HEAD','POST'])
@never_cache
def asignacion(request, pk):
    """Despacho: asignar domiciliario, dirección de recogida y pago al domiciliario."""
    empresa = _despachador(request)
    pedido = get_object_or_404(
        PedidoOnline, empresa=empresa, pk=pk, tipo_entrega=PedidoOnline.Entrega.ENVIO,
    )
    config = get_object_or_404(ConfiguracionDomicilios, empresa=empresa)
    candidatos = servicios.disponibles(empresa)
    direcciones = DireccionRecogida.objects.filter(configuracion=config, activa=True)

    if request.method == 'POST':
        try:
            accion = request.POST.get('accion')
            kwargs = dict(
                empresa=empresa, pedido_id=pk,
                usuario=request.user, enlace_base=enlace(request),
            )
            if accion == 'asignar':
                servicios.asignar(
                    domiciliario_id=int(request.POST.get('domiciliario') or 0),
                    direccion_recogida_id=request.POST.get('direccion_recogida') or None,
                    pago_domiciliario=request.POST.get('pago_domiciliario') or 0,
                    **kwargs,
                )
            elif accion == 'cancelar':
                servicios.cancelar(**kwargs)
            elif accion == 'renovar_pin':
                servicios.renovar_pin(
                    empresa=empresa, pedido_id=pk, usuario=request.user,
                    nota=request.POST.get('nota', ''),
                )
            else:
                raise ValueError('Acción inválida.')
        except (ValueError, IntegrityError) as exc:
            messages.error(
                request,
                str(exc) if isinstance(exc, ValueError) else 'El pedido o domiciliario ya fue asignado.',
            )
        else:
            messages.success(request, 'Servicio actualizado.')
        return redirect('tienda:domicilio_asignacion', pk=pk)

    actual = (
        pedido.domicilios.filter(abierto=True)
        .select_related('domiciliario__usuario', 'direccion_recogida')
        .first()
    )
    # Info de pago para mostrar
    if pedido.medio_pago == 'en_linea' and pedido.estado_pago == 'aprobado':
        pago_texto = 'Ya pagado'
        valor_recaudar = 0
    else:
        pago_texto = 'Contraentrega'
        valor_recaudar = sum((i.subtotal for i in pedido.items.all()), 0)

    return render(request, 'tienda/domicilios/asignacion.html', {
        'pedido': pedido,
        'candidatos': candidatos,
        'direcciones': direcciones,
        'items': pedido.items.all(),
        'actual': actual,
        'pago_texto': pago_texto,
        'valor_recaudar': valor_recaudar,
        'pin_renovable': bool(actual and servicios.pin_requiere_despacho(actual)),
        'historial': pedido.domicilios.prefetch_related(
            Prefetch('eventos', queryset=_eventos().prefetch_related('notificaciones')),
        ).select_related('domiciliario__usuario', 'direccion_recogida'),
        'seccion_tienda': 'pedidos',
    })


@login_required
@requiere_modulo('tienda_online')
@require_http_methods(['GET', 'HEAD'])
@never_cache
def portal(request):
    """Lista de servicios del domiciliario."""
    d = _domiciliario(request)
    actual = (
        d.servicios.filter(abierto=True)
        .select_related('pedido', 'direccion_recogida')
        .first()
    )
    historial = (
        d.servicios.filter(abierto=False)
        .select_related('pedido')
        .order_by('-cerrado', '-pk')[:20]
    )
    return render(request, 'tienda/domicilios/portal.html', {
        'domiciliario': d,
        'actual': actual,
        'historial': historial,
    })


@login_required
@requiere_modulo('tienda_online')
@require_POST
@never_cache
def disponibilidad(request):
    d = _domiciliario(request)
    try:
        servicios.cambiar_disponibilidad(
            d, request.POST.get('disponible') == '1', request.user,
        )
        messages.success(request, 'Disponibilidad actualizada.')
    except ValueError as exc:
        messages.error(request, str(exc))
    return redirect('tienda:domiciliario_panel')


def _navegacion(servicio):
    """Enlaces a Waze y Google Maps para recogida y entrega."""
    recogida = servicio.direccion_recogida
    r_lat, r_lon = float(recogida.latitud), float(recogida.longitud)
    d_lat = float(servicio.destino_latitud) if servicio.destino_latitud is not None else None
    d_lon = float(servicio.destino_longitud) if servicio.destino_longitud is not None else None

    def google(lat, lon, texto):
        if lat is not None and lon is not None:
            return f'https://www.google.com/maps/dir/?api=1&destination={lat},{lon}'
        from urllib.parse import quote
        return f'https://www.google.com/maps/dir/?api=1&destination={quote(texto)}'

    def waze(lat, lon):
        if lat is None or lon is None:
            return ''
        return f'https://waze.com/ul?ll={lat}%2C{lon}&navigate=yes'

    return {
        'recogida_google': google(r_lat, r_lon, servicio.origen_texto),
        'recogida_waze': waze(r_lat, r_lon),
        'entrega_google': google(d_lat, d_lon, servicio.destino_texto),
        'entrega_waze': waze(d_lat, d_lon),
    }


ACCIONES_PORTAL = {
    ServicioDomicilio.Estado.ACEPTADO: 'Aceptar pedido',
    ServicioDomicilio.Estado.RECHAZADO: 'Rechazar',
    ServicioDomicilio.Estado.RECOGIDO: 'Marcar recogido',
    ServicioDomicilio.Estado.EN_CAMINO: 'Voy hacia el cliente',
    ServicioDomicilio.Estado.ENTREGADO: 'Confirmar entrega',
}


@login_required
@requiere_modulo('tienda_online')
@require_http_methods(['GET', 'HEAD', 'POST'])
@never_cache
@sensitive_post_parameters('pin')
def servicio(request, token):
    """Página del link del domiciliario: aceptar, rutas, foto y PIN."""
    d = _domiciliario(request)
    s = get_object_or_404(
        d.servicios.select_related('pedido', 'direccion_recogida'),
        token=token,
        pedido__empresa=d.empresa,
    )
    estados = servicios.TRANSICIONES.get(s.estado, ()) if s.abierto else ()
    post = request.method == 'POST'
    elegido = request.POST.get('estado')
    acciones = []
    for estado in estados:
        ligado = post and estado == elegido
        form = EvidenciaForm(
            request.POST if ligado else None,
            request.FILES if ligado else None,
            estados=(estado,),
            solo_accion=estado,
            requiere_pin=bool(s.pin_cifrado),
            initial={'estado': estado},
        )
        if ligado and form.is_valid():
            try:
                servicios.avanzar(
                    domiciliario=d, token=s.token, usuario=request.user,
                    enlace_base=enlace(request), **form.cleaned_data,
                )
            except ValueError as exc:
                form.add_error(None, str(exc))
            else:
                messages.success(request, 'Estado actualizado.')
                return redirect('tienda:domiciliario_servicio', token=token)
        acciones.append({
            'texto': ACCIONES_PORTAL.get(estado, estado),
            'form': form,
            'principal': estado not in (ServicioDomicilio.Estado.RECHAZADO,),
            'es_entrega': estado == ServicioDomicilio.Estado.ENTREGADO,
        })

    telefono = normalizar_telefono(s.pedido.cliente_telefono)
    telefono = telefono if telefono.startswith('57') and len(telefono) == 12 else ''

    return render(request, 'tienda/domicilios/servicio.html', {
        'domiciliario': d,
        'servicio': s,
        'pedido': s.pedido,
        'acciones': acciones,
        'transicion_invalida': post and elegido not in estados,
        'nota_anterior': request.POST.get('nota', '')[:1000] if post and elegido not in estados else '',
        'firma': f'{s.estado}:{int(s.abierto)}',
        'eventos': _eventos().filter(servicio=s),
        'navegacion': _navegacion(s),
        'telefono': telefono,
    }, status=400 if post else 200)


def foto(request, pk):
    qs = EventoDomicilio.objects.select_related('servicio__pedido')
    if request.user.role == 'domiciliario':
        d = _domiciliario(request)
        qs = qs.filter(servicio__domiciliario=d, servicio__pedido__empresa=d.empresa)
    else:
        qs = qs.filter(servicio__pedido__empresa=_despachador(request))
    evidencia = get_object_or_404(qs,pk=pk,foto__isnull=False)
    return HttpResponse(bytes(evidencia.foto),content_type='image/jpeg',headers={'X-Content-Type-Options':'nosniff'})


@login_required
@requiere_modulo('tienda_online')
@never_cache
def buscar_ubicacion(request):
    import hashlib
    import json
    from urllib.parse import urlencode, urlsplit
    from urllib.request import Request, urlopen
    from django.core.cache import cache
    from django.http import JsonResponse

    _despachador(request, admin=True)
    if request.method != 'GET':
        return JsonResponse({'error': 'Método inválido.'}, status=405)
    endpoint = getattr(settings, 'DOMICILIOS_GEOCODER_URL', '').strip().rstrip('/')
    host = urlsplit(endpoint).hostname
    if not host or host.lower().endswith('nominatim.openstreetmap.org'):
        return JsonResponse({'error': 'Configura DOMICILIOS_GEOCODER_URL con tu servicio Nominatim propio o contratado.'}, status=503)
    ciudad = request.GET.get('ciudad', '').strip()[:100]
    texto = request.GET.get('texto', '').strip()[:200]
    zona = request.GET.get('zona') == '1'
    if not ciudad:
        return JsonResponse({'error': 'Selecciona la ciudad.'}, status=400)
    consulta = ', '.join(filter(None, [texto, ciudad, 'Colombia']))
    clave = 'domicilios:geocoder:' + hashlib.sha256((endpoint+consulta+str(zona)).encode()).hexdigest()
    resultado = cache.get(clave)
    if resultado is not None:
        return JsonResponse(resultado)
    url = endpoint + '/search?' + urlencode({
        'q': consulta, 'format':'jsonv2', 'countrycodes':'co', 'limit':5,
        'polygon_geojson':int(zona), 'addressdetails':1,
    })
    try:
        with urlopen(Request(url, headers={'User-Agent':'GLTCloudERP-Domicilios/1.0','Accept':'application/json'}), timeout=12) as respuesta:
            datos = json.loads(respuesta.read(3000000))
        if not isinstance(datos, list):
            raise ValueError()
        opciones = []
        for dato in datos:
            geo = dato.get('geojson')
            if zona and (not geo or geo.get('type') not in ('Polygon','MultiPolygon')):
                continue
            opciones.append({'nombre':dato.get('display_name',''), 'lat':float(dato['lat']),
                             'lon':float(dato['lon']), 'geometria':geo if zona else None})
        resultado = {'opciones':opciones}
        cache.set(clave,resultado,86400)
    except Exception:
        return JsonResponse({'error':'No se pudo consultar el servicio de mapas. Intenta nuevamente.'},status=502)
    return JsonResponse(resultado)

import json
from io import BytesIO
from urllib.parse import quote, urlencode, urlsplit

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
from .domicilios_models import ConfiguracionDomicilios, Domiciliario, EventoDomicilio, OperacionDomicilio, ServicioDomicilio, ZonaDomicilio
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


def _enlaces_navegacion(direccion, latitud, longitud):
    punto = f'{latitud},{longitud}' if latitud is not None and longitud is not None else ''
    return {
        'google': 'https://www.google.com/maps/dir/?' + urlencode(
            {'api': 1, 'destination': punto or direccion}, safe=',' if punto else '',
        ),
        'waze': f'https://waze.com/ul?ll={punto}&navigate=yes' if punto else '',
    }


def _mapa(origen, destino, latitud, longitud):
    punto = f'{latitud},{longitud}' if latitud is not None and longitud is not None else destino
    datos = _enlaces_navegacion(destino, latitud, longitud)
    if not datos['waze']:
        datos['waze'] = 'https://waze.com/ul?' + urlencode({'q': destino})
    datos['ruta'] = 'https://www.openstreetmap.org/search?' + urlencode({'query': punto})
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
    ciudad = forms.ChoiceField(label='Ciudad')
    latitud = forms.DecimalField(required=False, min_value=-90, max_value=90, decimal_places=6, widget=forms.HiddenInput)
    longitud = forms.DecimalField(required=False, min_value=-180, max_value=180, decimal_places=6, widget=forms.HiddenInput)

    radio_maximo_km = forms.DecimalField(
        label='Distancia máxima desde el local (km)', min_value=1, max_value=500, max_digits=6, decimal_places=2,
        help_text='Se aplica a las zonas sin límites ni radio propios.',
    )

    class Meta:
        model = ConfiguracionDomicilios
        fields = ('activo','ciudad','direccion','latitud','longitud','radio_maximo_km','correo','whatsapp','condiciones','exigir_pin_entrega')

    def __init__(self, *args, empresa=None, **kwargs):
        self.empresa = empresa
        super().__init__(*args, **kwargs)
        nombres = list(CIUDADES_PRINCIPALES)
        actual = self.instance.ciudad if self.instance.pk else ''
        if actual:
            conocida = next((n for n in nombres if servicios.clave(n) == servicios.clave(actual)), None)
            if conocida:
                self.initial['ciudad'] = conocida
            else:
                nombres.append(actual)
        self.fields['ciudad'].choices = [('', 'Selecciona una ciudad')] + [(n,n) for n in sorted(nombres)]

    def clean_direccion(self):
        return abreviar_direccion(self.cleaned_data['direccion'])

    def clean(self):
        datos = super().clean()
        if (datos.get('latitud') is None) != (datos.get('longitud') is None):
            raise forms.ValidationError('Selecciona la ubicación del local en el mapa.')
        if datos.get('latitud') is not None and not geo.en_colombia(datos['latitud'], datos['longitud']):
            raise forms.ValidationError('La ubicación del local debe estar en Colombia.')
        if datos.get('activo') and self.empresa is not None:
            config = self.instance if self.instance.pk else None
            pendientes = [p['texto'] for p in servicios.preparacion(
                self.empresa, config, local_con_coordenadas=datos.get('latitud') is not None,
            ) if not p['ok']]
            if pendientes:
                raise forms.ValidationError(
                    'Para activar Domicilios GLT falta: ' + '; '.join(pendientes) + '. '
                    'Guarda la configuración sin activar, completa esos pasos y vuelve a activarla.')
        return datos


class ZonaForm(CamposGLT, forms.ModelForm):
    tarifa = forms.DecimalField(min_value=0, max_digits=12, decimal_places=2)
    radio_km = forms.DecimalField(
        label='Radio de cobertura (km)', required=False, min_value=0.1, max_value=200, max_digits=6, decimal_places=2,
        help_text='Marca el centro en el mapa y define el radio, o selecciona los límites encontrados.',
    )
    latitud = forms.DecimalField(required=False, min_value=-90, max_value=90, decimal_places=6, widget=forms.HiddenInput)
    longitud = forms.DecimalField(required=False, min_value=-180, max_value=180, decimal_places=6, widget=forms.HiddenInput)
    geometria = forms.CharField(required=False, widget=forms.HiddenInput)

    class Meta:
        model = ZonaDomicilio
        fields = ('ciudad','barrio','tarifa','activa','radio_km','latitud','longitud','geometria')

    def __init__(self, *args, **kwargs):
        kwargs.setdefault('auto_id', 'id_zona_%s')
        super().__init__(*args, **kwargs)
        if self.instance.pk and self.instance.geometria:
            self.initial['geometria'] = json.dumps(self.instance.geometria, separators=(',', ':'))

    def clean_geometria(self):
        valor = (self.cleaned_data.get('geometria') or '').strip()
        if not valor:
            return None
        if len(valor) > 3_000_000:
            raise forms.ValidationError('Los límites de la zona son demasiado grandes.')
        try:
            return geo.normalizar_geometria(json.loads(valor))
        except (ValueError, TypeError) as exc:
            raise forms.ValidationError('Los límites de la zona no son válidos. Búscalos de nuevo o quítalos.') from exc

    def clean(self):
        datos = super().clean()
        lat, lon, radio = datos.get('latitud'), datos.get('longitud'), datos.get('radio_km')
        if (lat is None) != (lon is None):
            self.add_error('radio_km', 'Marca el centro de la zona en el mapa.')
        elif lat is not None and not geo.en_colombia(lat, lon):
            self.add_error('radio_km', 'El centro de la zona debe estar en Colombia.')
        elif radio and lat is None and not datos.get('geometria'):
            self.add_error('radio_km', 'Marca el centro de la zona en el mapa para usar un radio.')
        elif lat is not None and not radio and not datos.get('geometria'):
            self.add_error('radio_km', 'Define el radio de cobertura en kilómetros.')
        return datos


class RepartidorForm(CamposGLT, forms.Form):
    username = forms.CharField(label='Usuario', max_length=150)
    nombre = forms.CharField(max_length=150)
    apellido = forms.CharField(required=False, max_length=150)
    telefono = forms.CharField(max_length=30)
    correo = forms.EmailField()
    clave = forms.CharField(required=False, widget=forms.PasswordInput, max_length=128)
    activo = forms.BooleanField(required=False, initial=True)
    disponible = forms.BooleanField(required=False, initial=True)

    def __init__(self, *args, domiciliario=None, **kwargs):
        self.domiciliario = domiciliario
        if domiciliario:
            u = domiciliario.usuario
            kwargs['initial'] = dict(username=u.username, nombre=u.first_name, apellido=u.last_name,
                                     telefono=u.telefono, correo=u.email, activo=domiciliario.activo,
                                     disponible=domiciliario.disponible)
        super().__init__(*args, **kwargs)

    def clean(self):
        datos = super().clean()
        qs = get_user_model().objects.filter(username__iexact=datos.get('username', ''))
        if self.domiciliario:
            qs = qs.exclude(pk=self.domiciliario.usuario_id)
        if qs.exists():
            self.add_error('username', 'El usuario ya existe.')
        if not datos.get('clave') and not self.domiciliario:
            self.add_error('clave', 'Define una contraseña para el domiciliario.')
        elif datos.get('clave'):
            usuario = get_user_model()(username=datos.get('username',''), email=datos.get('correo',''),
                                      first_name=datos.get('nombre',''), last_name=datos.get('apellido',''))
            try:
                validate_password(datos['clave'], usuario)
            except forms.ValidationError as exc:
                self.add_error('clave', exc)
        return datos

    @transaction.atomic
    def guardar(self, empresa):
        datos = self.cleaned_data
        d = self.domiciliario or Domiciliario(empresa=empresa)
        usuario = d.usuario if d.pk else get_user_model()(empresa=empresa, role='domiciliario')
        if d.pk and (usuario.role != 'domiciliario' or usuario.empresa_id != empresa.pk):
            raise ValueError('La cuenta ya no es exclusiva del portal de domicilios.')
        if d.pk and not datos['activo'] and d.servicios.filter(abierto=True).exists():
            raise ValueError('Resuelve o reasigna su servicio abierto antes de desactivarlo.')
        usuario.username = datos['username']
        usuario.first_name = datos['nombre']
        usuario.last_name = datos['apellido']
        usuario.email = datos['correo']
        usuario.telefono = datos['telefono']
        usuario.is_active = datos['activo']
        if datos['clave']:
            usuario.set_password(datos['clave'])
        usuario.full_clean(exclude=['password'])
        usuario.save()
        d.usuario = usuario
        d.activo = datos['activo']
        d.disponible = datos['disponible']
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
            if solo_accion not in (E.ENTREGADO, E.INCIDENCIA, E.RECHAZADO):
                self.fields.pop('nota')
            elif solo_accion == E.INCIDENCIA:
                self.fields['nota'].required = True
                self.fields['nota'].error_messages['required'] = 'Describe la incidencia.'
            if solo_accion not in (E.ENTREGADO, E.INCIDENCIA, E.RECHAZADO):
                self.fields.pop('foto')
            elif solo_accion == E.ENTREGADO:
                self.fields['foto'].required = True
                self.fields['foto'].error_messages['required'] = 'Adjunta una foto de la entrega.'
            else:
                self.fields['foto'].label = 'Foto opcional'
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
@requiere_modulo(servicios.CODIGO_MODULO)
@require_http_methods(['GET','HEAD','POST'])
def panel(request):
    empresa = _despachador(request, admin=True)
    config = ConfiguracionDomicilios.objects.filter(empresa=empresa).first()
    form = ConfigForm(instance=config, empresa=empresa)
    zona = None
    repartidor = None
    if request.GET.get('zona') and config:
        zona = get_object_or_404(config.zonas, pk=request.GET['zona'])
    if request.GET.get('domiciliario'):
        repartidor = get_object_or_404(Domiciliario, empresa=empresa, pk=request.GET['domiciliario'])
    fzona = ZonaForm(instance=zona)
    frepartidor = RepartidorForm(domiciliario=repartidor)
    if request.method == 'POST':
        accion = request.POST.get('accion')
        if accion == 'config':
            form = ConfigForm(request.POST, instance=config, empresa=empresa)
            if form.is_valid():
                obj = form.save(commit=False)
                obj.empresa = empresa
                with transaction.atomic():
                    obj.save()
                    OperacionDomicilio.objects.create(
                        empresa=empresa, usuario=request.user, accion='Configuración guardada', objeto_id=obj.pk,
                    )
                messages.success(request, 'Configuración guardada.')
                return redirect('tienda:domicilios_panel')
        elif accion == 'zona' and config:
            fzona = ZonaForm(request.POST, instance=zona)
            if fzona.is_valid():
                z = fzona.save(commit=False)
                z.configuracion = config
                z.clave_ciudad, z.clave_barrio = servicios.clave(z.ciudad), servicios.clave(z.barrio)
                try:
                    with transaction.atomic():
                        z.save()
                        OperacionDomicilio.objects.create(
                            empresa=empresa, usuario=request.user, accion='Zona guardada', objeto_id=z.pk,
                        )
                except IntegrityError:
                    fzona.add_error(None, 'Ya existe una zona con esta ciudad y barrio.')
                else:
                    messages.success(request, 'Zona guardada.')
                    return redirect('tienda:domicilios_panel')
        elif accion == 'repartidor':
            frepartidor = RepartidorForm(request.POST, domiciliario=repartidor)
            if frepartidor.is_valid():
                try:
                    with transaction.atomic():
                        d = frepartidor.guardar(empresa)
                        OperacionDomicilio.objects.create(
                            empresa=empresa, usuario=request.user, accion='Domiciliario guardado', objeto_id=d.pk,
                        )
                except (ValueError, forms.ValidationError, IntegrityError):
                    frepartidor.add_error(None, 'No se pudo guardar. Verifica el usuario y sus servicios abiertos.')
                else:
                    messages.success(request, 'Domiciliario guardado.')
                    return redirect('tienda:domicilios_panel')
    historial = ServicioDomicilio.objects.filter(pedido__empresa=empresa).select_related('pedido','domiciliario__usuario')
    estado = ServicioDomicilio.Estado
    hitos = EventoDomicilio.objects.filter(servicio_id=OuterRef('pk'), latitud__isnull=False).order_by('-creado','-pk')
    abiertos = historial.filter(abierto=True).annotate(
        ultima_latitud=Subquery(hitos.values('latitud')[:1]),
        ultima_longitud=Subquery(hitos.values('longitud')[:1]),
        ultima_ubicacion=Subquery(hitos.values('creado')[:1]),
    )[:50]
    ubicaciones = []
    if config:
        for s in abiertos:
            mapa = (_mapa(s.origen, s.destino, s.ultima_latitud, s.ultima_longitud)
                    if s.ultima_ubicacion else _mapas(s.pedido, config)['mapa_destino'])
            ubicaciones.append({'servicio': s, 'mapa': mapa})
    pagina = Paginator(historial, 25).get_page(request.GET.get('page'))
    entregados = historial.filter(estado=estado.ENTREGADO)
    return render(request, 'tienda/domicilios/panel.html', {
        'form':form,'fzona':fzona,'frepartidor':frepartidor,'config':config,
        'zonas':config.zonas.all() if config else (), 'historial':pagina,
        'ubicaciones':ubicaciones, 'entregados':entregados.count(),
        'incidencias':historial.filter(eventos__estado=estado.INCIDENCIA).distinct().count(),
        'rechazados':historial.filter(estado=estado.RECHAZADO).count(),
        'promedio':entregados.aggregate(valor=Avg(F('cerrado')-F('creado')))['valor'],
        'domiciliarios': Domiciliario.objects.filter(empresa=empresa).select_related('usuario').annotate(
            ocupado=Exists(
                ServicioDomicilio.objects.filter(domiciliario_id=OuterRef('pk'), abierto=True)
            )
        ),
        'alertas': servicios.alertas(empresa),
        'preparacion': (preparacion := servicios.preparacion(empresa, config)),
        'preparacion_lista': all(p['ok'] for p in preparacion),
        'seccion_activa': 'domicilios_glt', 'seccion_tienda':'domicilios',
    })


@login_required
@requiere_modulo(servicios.CODIGO_MODULO)
@never_cache
def alertas(request):
    """Fragmento de «Requiere atención» que el panel consulta cada pocos segundos."""
    empresa = _despachador(request)
    return render(request, 'tienda/domicilios/_alertas.html', {'alertas': servicios.alertas(empresa)})


@login_required
@requiere_modulo(servicios.CODIGO_MODULO)
@require_http_methods(['GET','HEAD','POST'])
@never_cache
def asignacion(request, pk):
    empresa = _despachador(request)
    pedido = get_object_or_404(PedidoOnline, empresa=empresa, pk=pk, tipo_entrega=PedidoOnline.Entrega.ENVIO)
    config = get_object_or_404(ConfiguracionDomicilios, empresa=empresa)
    candidatos = servicios.disponibles(empresa)
    if request.method == 'POST':
        try:
            accion = request.POST.get('accion')
            kwargs = dict(empresa=empresa,pedido_id=pk,usuario=request.user,enlace_base=enlace(request))
            if accion == 'asignar':
                servicios.asignar(domiciliario_id=int(request.POST.get('domiciliario','')),**kwargs)
            elif accion == 'cancelar':
                servicios.cancelar(**kwargs)
            elif accion == 'reanudar':
                servicios.resolver_incidencia(**kwargs)
            elif accion == 'renovar_pin':
                servicios.renovar_pin(empresa=empresa, pedido_id=pk, usuario=request.user,
                                      nota=request.POST.get('nota', ''))
            else:
                raise ValueError('Acción inválida.')
        except (ValueError, IntegrityError) as exc:
            messages.error(request, str(exc) if isinstance(exc, ValueError) else 'El pedido o domiciliario ya fue asignado.')
        else:
            messages.success(request, 'Servicio actualizado.')
        return redirect('tienda:domicilio_asignacion',pk=pk)
    actual = pedido.domicilios.filter(abierto=True).select_related('domiciliario__usuario').first()
    avisos_repartidor = {}
    base = urlsplit(getattr(settings, 'DOMICILIOS_BASE_URL', '').strip())
    if actual and base.scheme == 'https' and base.hostname and base.hostname not in ('localhost', '127.0.0.1', '::1'):
        conductor = actual.domiciliario.usuario
        ruta = reverse('tienda:domiciliario_servicio', args=[actual.token])
        url = enlace(request)(ruta)
        asunto = f'Domicilios GLT · {pedido.numero_display}'
        texto = f'Tienes asignado el pedido {pedido.numero_display}. Abre tu servicio: {url}'
        telefono = normalizar_telefono(conductor.telefono or '')
        avisos_repartidor = {
            'url': url,
            'correo': (
                'mailto:' + quote(conductor.email, safe='@') + '?' +
                urlencode({'subject': asunto, 'body': texto}, quote_via=quote)
            ) if conductor.email else '',
            'whatsapp': 'https://wa.me/' + telefono + '?' + urlencode({'text': texto}) if telefono else '',
        }
    return render(request,'tienda/domicilios/asignacion.html',{
        'pedido':pedido, 'candidatos':candidatos, 'items':pedido.items.all(),
        'actual': actual, 'avisos_repartidor': avisos_repartidor,
        'pin_renovable': bool(actual and servicios.pin_requiere_despacho(actual)),
        'historial':pedido.domicilios.prefetch_related(
            Prefetch('eventos', queryset=_eventos().prefetch_related('notificaciones')),
        ).select_related('domiciliario__usuario'),
        'seccion_activa': 'domicilios_glt', **_mapas(pedido,config),
    })


@login_required
@requiere_modulo(servicios.CODIGO_MODULO)
@never_cache
def portal(request):
    d = _domiciliario(request)
    lista = list(d.servicios.filter(pedido__empresa=d.empresa).select_related('pedido').order_by(
        '-abierto', '-creado', '-pk',
    )[:50])
    for item in lista:
        item.direccion_breve = abreviar_direccion(item.pedido.direccion_entrega or item.destino)
    actual = next((item for item in lista if item.abierto), None)
    return render(request, 'tienda/domicilios/portal.html', {
        'domiciliario': d, 'actual': actual, 'historial': [item for item in lista if not item.abierto],
        'activos': int(actual is not None),
        'firma': '|'.join(f'{item.pk}:{item.estado}:{int(item.abierto)}' for item in lista),
    })


@login_required
@requiere_modulo(servicios.CODIGO_MODULO)
@require_POST
def disponibilidad(request):
    d = _domiciliario(request)
    valor = request.POST.get('disponible')
    if valor not in ('1', '0'):
        return HttpResponse('Disponibilidad inválida.', status=400)
    try:
        servicios.cambiar_disponibilidad(d, valor == '1', request.user)
    except ValueError as exc:
        messages.error(request, str(exc))
    else:
        messages.success(request, 'Disponibilidad actualizada.')
    return redirect('tienda:domiciliario_panel')


ACCIONES_PORTAL = {
    'aceptado': 'Acepto',
    'hacia_tienda': 'Voy a la tienda',
    'recogido': 'Recogí el pedido',
    'hacia_cliente': 'Voy donde el cliente',
    'entregado': 'Entregado',
    'incidencia': 'Reportar incidencia',
    'rechazado': 'Rechazar',
}


def _navegacion(servicio, config):
    pedido = servicio.pedido
    if servicio.recogido:
        latitud, longitud = pedido.latitud_entrega, pedido.longitud_entrega
        direccion, etiqueta = servicio.destino, 'Entrega'
    else:
        latitud, longitud = config.latitud, config.longitud
        direccion, etiqueta = servicio.origen, 'Recogida'
    return {
        'direccion': direccion, 'etiqueta': etiqueta,
        **_enlaces_navegacion(direccion, latitud, longitud),
    }


@login_required
@requiere_modulo(servicios.CODIGO_MODULO)
@require_http_methods(['GET','HEAD','POST'])
@never_cache
@sensitive_post_parameters('pin')
def servicio(request, token):
    d = _domiciliario(request)
    s = get_object_or_404(d.servicios.select_related('pedido'),token=token,pedido__empresa=d.empresa)
    config = get_object_or_404(ConfiguracionDomicilios,empresa=d.empresa)
    estados = servicios.TRANSICIONES.get(s.estado,()) if s.abierto else ()
    post = request.method == 'POST'
    elegido = request.POST.get('estado')
    acciones = []
    for estado in estados:
        ligado = post and estado == elegido
        form = EvidenciaForm(
            request.POST if ligado else None, request.FILES if ligado else None,
            estados=(estado,), solo_accion=estado, requiere_pin=bool(s.pin_cifrado),
            initial={'estado': estado},
        )
        if ligado and form.is_valid():
            try:
                servicios.avanzar(domiciliario=d, token=s.token, usuario=request.user,
                                  enlace_base=enlace(request), **form.cleaned_data)
            except ValueError as exc:
                form.add_error(None, str(exc))
            else:
                messages.success(request, 'Estado actualizado.')
                return redirect('tienda:domiciliario_servicio', token=token)
        acciones.append({'texto': ACCIONES_PORTAL[estado], 'form': form,
                         'principal': estado not in ('incidencia', 'rechazado'),
                         'es_entrega': estado == ServicioDomicilio.Estado.ENTREGADO})
    telefono = normalizar_telefono(s.pedido.cliente_telefono)
    telefono = telefono if telefono.startswith('57') and len(telefono) == 12 else ''
    return render(request, 'tienda/domicilios/servicio.html', {
        'domiciliario': d, 'servicio': s, 'pedido': s.pedido, 'acciones': acciones,
        'transicion_invalida': post and elegido not in estados,
        'nota_anterior': request.POST.get('nota', '')[:1000] if post and elegido not in estados else '',
        'firma': f'{s.estado}:{int(s.abierto)}',
        'eventos': _eventos().filter(servicio=s), 'navegacion': _navegacion(s, config), 'telefono': telefono,
    }, status=400 if post else 200)


@login_required
@requiere_modulo(servicios.CODIGO_MODULO)
@never_cache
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
@requiere_modulo(servicios.CODIGO_MODULO)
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

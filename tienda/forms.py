import re
from io import BytesIO
from os.path import splitext

from django import forms
from django.core.files.base import ContentFile
from django.db import transaction

from . import cifrado, services, temas
from .pagos import wompi
from .models import PedidoOnline, TiendaBanner, TiendaCategoriaDestacada, TiendaConfig

MAX_IMAGEN_BYTES = 3 * 1024 * 1024


def _validar_imagen(archivo):
    if archivo and hasattr(archivo, 'size') and archivo.size > MAX_IMAGEN_BYTES:
        raise forms.ValidationError('La imagen no puede pesar más de 3 MB.')
    return archivo


def optimizar_imagen(archivo, max_lado):
    """Reduce y recomprime una imagen recién subida (JPEG, o PNG si tiene
    transparencia). Las imágenes ya guardadas no se tocan."""
    from PIL import Image, ImageOps
    # Un FieldFile ya guardado tiene `_committed=True`; una subida nueva no tiene el atributo.
    if not archivo or getattr(archivo, '_committed', False) or not hasattr(archivo, 'read'):
        return archivo
    try:
        archivo.seek(0)
        img = ImageOps.exif_transpose(Image.open(archivo))
        img.load()
    except Exception:
        raise forms.ValidationError('El archivo no es una imagen válida.')
    con_alfa = img.mode in ('RGBA', 'LA') or (img.mode == 'P' and 'transparency' in img.info)
    img.thumbnail((max_lado, max_lado))
    buf = BytesIO()
    if con_alfa:
        img.convert('RGBA').save(buf, 'PNG', optimize=True)
        extension = '.png'
    else:
        img.convert('RGB').save(buf, 'JPEG', quality=82, optimize=True, progressive=True)
        extension = '.jpg'
    return ContentFile(buf.getvalue(), name=splitext(archivo.name)[0][:60] + extension)


def preparar_fotos(archivos):
    """Valida (peso y que sean imágenes reales) y optimiza varias subidas.
    Devuelve `(validas, errores)`: una foto mala no impide guardar las buenas."""
    validas, errores = [], []
    for archivo in archivos:
        try:
            validas.append(optimizar_imagen(_validar_imagen(archivo), 1600))
        except forms.ValidationError as exc:
            errores.append(f'{archivo.name}: {exc.messages[0]}')
    return validas, errores


def _switch(**attrs):
    return forms.CheckboxInput(attrs={'class': 'form-check-input', 'role': 'switch', **attrs})


class TemaForm(forms.ModelForm):
    """Elegir el tema visual. Solo acepta códigos registrados en `temas.TEMAS`."""

    tema = forms.ChoiceField(
        label='Tema', widget=forms.RadioSelect,
        choices=[(t.codigo, t.nombre) for t in temas.lista_temas()],
    )

    class Meta:
        model = TiendaConfig
        fields = ('tema',)


class IdentidadForm(forms.ModelForm):
    class Meta:
        model = TiendaConfig
        fields = (
            'nombre_comercial', 'eslogan', 'logo', 'usar_colores_del_tema',
            'color_primario', 'color_secundario', 'tipografia',
        )
        widgets = {
            'nombre_comercial': forms.TextInput(attrs={'class': 'form-control'}),
            'eslogan': forms.TextInput(attrs={'class': 'form-control'}),
            'logo': forms.ClearableFileInput(attrs={'class': 'form-control', 'accept': 'image/*'}),
            'usar_colores_del_tema': _switch(),
            'color_primario': forms.TextInput(attrs={'type': 'color', 'class': 'form-control form-control-color'}),
            'color_secundario': forms.TextInput(attrs={'type': 'color', 'class': 'form-control form-control-color'}),
            'tipografia': forms.Select(attrs={'class': 'form-select'}),
        }

    def clean_logo(self):
        return optimizar_imagen(_validar_imagen(self.cleaned_data.get('logo')), 600)


class InicioForm(forms.ModelForm):
    class Meta:
        model = TiendaConfig
        fields = (
            'descripcion', 'mensaje_promocional', 'texto_pie', 'mostrar_barra_superior',
            'mostrar_contacto_encabezado', 'mostrar_categorias_inicio', 'mostrar_destacados', 'mostrar_novedades',
        )
        widgets = {
            'descripcion': forms.Textarea(attrs={'class': 'form-control', 'rows': 3}),
            'mensaje_promocional': forms.TextInput(attrs={'class': 'form-control'}),
            'texto_pie': forms.TextInput(attrs={'class': 'form-control'}),
            'mostrar_barra_superior': _switch(), 'mostrar_contacto_encabezado': _switch(),
            'mostrar_categorias_inicio': _switch(), 'mostrar_destacados': _switch(), 'mostrar_novedades': _switch(),
        }


class ContactoForm(forms.ModelForm):
    class Meta:
        model = TiendaConfig
        fields = (
            'email_contacto', 'telefono_contacto', 'whatsapp_contacto', 'direccion_contacto',
            'instagram_url', 'facebook_url', 'tiktok_url',
        )
        widgets = {nombre: forms.TextInput(attrs={'class': 'form-control'}) for nombre in (
            'telefono_contacto', 'whatsapp_contacto', 'direccion_contacto',
        )}
        widgets.update({
            'email_contacto': forms.EmailInput(attrs={'class': 'form-control'}),
            'instagram_url': forms.URLInput(attrs={'class': 'form-control', 'placeholder': 'https://instagram.com/...'}),
            'facebook_url': forms.URLInput(attrs={'class': 'form-control', 'placeholder': 'https://facebook.com/...'}),
            'tiktok_url': forms.URLInput(attrs={'class': 'form-control', 'placeholder': 'https://tiktok.com/@...'}),
        })


class BannerForm(forms.ModelForm):
    class Meta:
        model = TiendaBanner
        fields = ('posicion', 'imagen', 'titulo', 'subtitulo', 'texto_boton', 'enlace', 'orden', 'activo')
        widgets = {
            'posicion': forms.Select(attrs={'class': 'form-select'}),
            'imagen': forms.ClearableFileInput(attrs={'class': 'form-control', 'accept': 'image/*'}),
            'titulo': forms.TextInput(attrs={'class': 'form-control'}),
            'subtitulo': forms.TextInput(attrs={'class': 'form-control'}),
            'texto_boton': forms.TextInput(attrs={'class': 'form-control'}),
            'enlace': forms.TextInput(attrs={'class': 'form-control', 'placeholder': '/tienda/mi-tienda/?categoria=3 o https://...'}),
            'orden': forms.NumberInput(attrs={'class': 'form-control'}),
            'activo': _switch(),
        }

    def __init__(self, *args, empresa=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.empresa = empresa

    def clean_imagen(self):
        imagen = _validar_imagen(self.cleaned_data.get('imagen'))
        return optimizar_imagen(imagen, 1920)

    def clean(self):
        datos = super().clean()
        posicion = datos.get('posicion')
        if posicion and self.empresa is not None:
            otros = TiendaBanner.objects.filter(empresa=self.empresa, posicion=posicion)
            if self.instance.pk:
                otros = otros.exclude(pk=self.instance.pk)
            maximo = services.MAX_BANNERS.get(posicion, 3)
            if otros.count() >= maximo:
                self.add_error('posicion', f'Esta posición admite como máximo {maximo} banners. Elimina uno primero.')
        return datos


class CategoriasDestacadasForm(forms.Form):
    """Elige y ordena las categorías del inicio. Solo acepta categorías que
    tengan productos publicados en LA PROPIA empresa."""

    categorias = forms.MultipleChoiceField(required=False, widget=forms.CheckboxSelectMultiple)

    def __init__(self, *args, empresa, **kwargs):
        super().__init__(*args, **kwargs)
        self.empresa = empresa
        self.disponibles = list(services.categorias_con_productos(empresa))
        self.fields['categorias'].choices = [(str(c.pk), c.nombre) for c in self.disponibles]

    def clean(self):
        datos = super().clean()
        elegidas = datos.get('categorias') or []
        if len(elegidas) > services.MAX_CATEGORIAS_INICIO:
            raise forms.ValidationError(f'Elige como máximo {services.MAX_CATEGORIAS_INICIO} categorías.')
        ordenadas = []
        for pk in elegidas:
            try:
                orden = int(self.data.get(f'orden_{pk}') or 0)
            except ValueError:
                orden = 0
            ordenadas.append((int(pk), max(0, min(orden, 999))))
        datos['ordenadas'] = sorted(ordenadas, key=lambda t: (t[1], t[0]))
        return datos

    @transaction.atomic
    def save(self):
        actuales = {d.categoria_id: d for d in TiendaCategoriaDestacada.objects.filter(empresa=self.empresa)}
        nuevas = dict(self.cleaned_data['ordenadas'])
        TiendaCategoriaDestacada.objects.filter(empresa=self.empresa).exclude(categoria_id__in=nuevas).delete()
        for posicion, (pk, _) in enumerate(self.cleaned_data['ordenadas']):
            if pk in actuales:
                if actuales[pk].orden != posicion:
                    actuales[pk].orden = posicion
                    actuales[pk].save(update_fields=['orden'])
            else:
                TiendaCategoriaDestacada.objects.create(empresa=self.empresa, categoria_id=pk, orden=posicion)


class DisenoForm(forms.ModelForm):
    class Meta:
        model = TiendaConfig
        fields = (
            'nombre_comercial', 'eslogan', 'descripcion', 'logo', 'banner',
            'color_primario', 'color_secundario',
            'email_contacto', 'telefono_contacto', 'whatsapp_contacto', 'direccion_contacto',
        )
        widgets = {
            'nombre_comercial': forms.TextInput(attrs={'class': 'form-control'}),
            'eslogan': forms.TextInput(attrs={'class': 'form-control'}),
            'descripcion': forms.Textarea(attrs={'class': 'form-control', 'rows': 3}),
            'logo': forms.ClearableFileInput(attrs={'class': 'form-control', 'accept': 'image/*'}),
            'banner': forms.ClearableFileInput(attrs={'class': 'form-control', 'accept': 'image/*'}),
            'color_primario': forms.TextInput(attrs={'type': 'color', 'class': 'form-control form-control-color'}),
            'color_secundario': forms.TextInput(attrs={'type': 'color', 'class': 'form-control form-control-color'}),
            'email_contacto': forms.EmailInput(attrs={'class': 'form-control'}),
            'telefono_contacto': forms.TextInput(attrs={'class': 'form-control'}),
            'whatsapp_contacto': forms.TextInput(attrs={'class': 'form-control'}),
            'direccion_contacto': forms.TextInput(attrs={'class': 'form-control'}),
        }

    def clean_logo(self):
        return _validar_imagen(self.cleaned_data.get('logo'))

    def clean_banner(self):
        return _validar_imagen(self.cleaned_data.get('banner'))


class ConfiguracionForm(forms.ModelForm):
    class Meta:
        model = TiendaConfig
        fields = (
            'publicada', 'permite_recogida', 'permite_envio',
            'instrucciones_entrega', 'instrucciones_pago', 'dominio',
        )
        widgets = {
            'dominio': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'tienda.com'}),
            'publicada': forms.CheckboxInput(attrs={'class': 'form-check-input', 'role': 'switch'}),
            'permite_recogida': forms.CheckboxInput(attrs={'class': 'form-check-input', 'role': 'switch'}),
            'permite_envio': forms.CheckboxInput(attrs={'class': 'form-check-input', 'role': 'switch'}),
            'instrucciones_entrega': forms.Textarea(attrs={'class': 'form-control', 'rows': 3}),
            'instrucciones_pago': forms.Textarea(attrs={'class': 'form-control', 'rows': 3}),
        }

    def clean_dominio(self):
        """Normaliza el dominio (minúsculas, sin https:// ni rutas) y lo valida.
        Vacío se guarda como None para que `unique` no choque entre empresas."""
        valor = (self.cleaned_data.get('dominio') or '').strip().lower()
        if not valor:
            return None
        valor = re.sub(r'^https?://', '', valor).split('/')[0].rstrip('.')
        if not re.fullmatch(r'(?=.{1,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,}', valor):
            raise forms.ValidationError('Escribe solo el dominio, por ejemplo tienda.com (sin rutas ni espacios).')
        return valor

    def clean(self):
        datos = super().clean()
        if datos.get('publicada') and not (datos.get('permite_recogida') or datos.get('permite_envio')):
            raise forms.ValidationError(
                'Para abrir la tienda al público activa al menos una opción de entrega.'
            )
        return datos


class CheckoutForm(forms.Form):
    """Datos del comprador. Es un formulario PÚBLICO: valida todo en servidor
    y trae un campo trampa (`sitio_web`) contra bots."""

    cliente_nombre = forms.CharField(label='Nombre completo', max_length=150)
    cliente_documento = forms.CharField(label='Documento (opcional)', max_length=30, required=False)
    cliente_telefono = forms.CharField(label='Teléfono / WhatsApp', max_length=30)
    cliente_email = forms.EmailField(label='Correo (opcional)', required=False)
    tipo_entrega = forms.ChoiceField(label='Entrega', choices=PedidoOnline.Entrega.choices)
    direccion_entrega = forms.CharField(label='Dirección de entrega', max_length=200, required=False)
    ciudad_entrega = forms.CharField(label='Ciudad', max_length=100, required=False)
    notas_cliente = forms.CharField(
        label='Notas para la tienda', required=False, max_length=500,
        widget=forms.Textarea(attrs={'rows': 3}),
    )
    cupon_codigo = forms.CharField(label='Cupón de descuento (opcional)', max_length=40, required=False)
    medio_pago = forms.ChoiceField(label='Cómo quieres pagar', required=False, widget=forms.RadioSelect)
    clave = forms.CharField(max_length=64, required=False, widget=forms.HiddenInput)
    sitio_web = forms.CharField(required=False, widget=forms.HiddenInput)

    def __init__(self, *args, config=None, **kwargs):
        super().__init__(*args, **kwargs)
        from .domicilios_services import clave, configuracion_activa

        self.config_domicilios = configuracion_activa(config.empresa) if config else None
        if self.config_domicilios:
            cfg = self.config_domicilios
            ciudades = {clave(cfg.ciudad): cfg.ciudad}
            ciudades_envio = set()
            for nombre in cfg.zonas.filter(activa=True).values_list('ciudad', flat=True).order_by('ciudad'):
                ciudades_envio.add(ciudades.setdefault(clave(nombre), nombre))
            barrios = {}
            for nombre, barrio in cfg.zonas.filter(activa=True).exclude(clave_barrio='').values_list('ciudad', 'barrio').order_by('barrio'):
                barrios.setdefault(ciudades.get(clave(nombre), nombre), []).append(barrio)
            self.reglas_domicilio = {'recogida': cfg.ciudad, 'envio': sorted(ciudades_envio), 'barrios': barrios}
            self.fields['ciudad_entrega'] = forms.ChoiceField(
                label='Ciudad', choices=[('', 'Selecciona una ciudad'), *((v,v) for v in ciudades.values())],
                widget=forms.Select(attrs={'class':'form-select','data-ciudad-domicilio':''}),
            )
            self.fields['barrio_entrega'] = forms.CharField(
                label='Barrio', required=False, max_length=100,
                widget=forms.TextInput(attrs={'list': 'barriosDomicilio', 'autocomplete': 'off'}),
            )
            self.fields['latitud_entrega'] = forms.DecimalField(
                label='Latitud', required=False, min_value=-90, max_value=90, decimal_places=6, widget=forms.HiddenInput)
            self.fields['longitud_entrega'] = forms.DecimalField(
                label='Longitud', required=False, min_value=-180, max_value=180, decimal_places=6, widget=forms.HiddenInput)
            self.order_fields(['cliente_nombre', 'cliente_documento', 'cliente_telefono', 'cliente_email', 'tipo_entrega',
                               'ciudad_entrega', 'barrio_entrega', 'direccion_entrega', 'notas_cliente', 'cupon_codigo'])
        medios = [('manual', 'Pagar al recibir o por transferencia')]
        if config is not None and config.pago_en_linea_disponible:
            medios = [('en_linea', 'Pagar ahora en línea (tarjeta, PSE, Nequi…)')]
            if config.pago_manual_permitido:
                medios.append(('manual', 'Pagar al recibir o por transferencia'))
        self.medios_pago = medios
        self.fields['medio_pago'].choices = medios
        self.fields['medio_pago'].initial = medios[0][0]
        opciones = []
        if config is not None:
            if config.permite_recogida:
                opciones.append(PedidoOnline.Entrega.RECOGIDA)
            if config.permite_envio:
                opciones.append(PedidoOnline.Entrega.ENVIO)
        self.fields['tipo_entrega'].choices = [c for c in PedidoOnline.Entrega.choices if c[0] in opciones]
        for nombre, campo in self.fields.items():
            if nombre in ('clave', 'sitio_web', 'medio_pago'):
                continue
            campo.widget.attrs.setdefault('class', 'form-select' if nombre == 'tipo_entrega' else 'form-control')

    def clean_medio_pago(self):
        # Sin valor (o con uno no ofrecido) se usa el primero permitido por la tienda.
        elegido = self.cleaned_data.get('medio_pago')
        return elegido or self.medios_pago[0][0]

    def clean_sitio_web(self):
        if self.cleaned_data.get('sitio_web'):
            raise forms.ValidationError('Solicitud inválida.')
        return ''

    def clean_cliente_telefono(self):
        telefono = self.cleaned_data['cliente_telefono'].strip()
        if len(re.sub(r'\D', '', telefono)) < 7:
            raise forms.ValidationError('Ingresa un teléfono válido.')
        return telefono

    def clean(self):
        datos = super().clean()
        if self.config_domicilios and datos.get('ciudad_entrega') and datos.get('tipo_entrega'):
            from .domicilios_services import validar_entrega

            try:
                validar_entrega(self.config_domicilios, datos)
            except forms.ValidationError as exc:
                for campo, errores in exc.error_dict.items():
                    if campo not in self.errors:
                        self.add_error(campo, forms.ValidationError(errores))
        if datos.get('tipo_entrega') == PedidoOnline.Entrega.ENVIO:
            if not (datos.get('direccion_entrega') or '').strip():
                self.add_error('direccion_entrega', 'La dirección es obligatoria para envíos.')
            if not (datos.get('ciudad_entrega') or '').strip():
                self.add_error('ciudad_entrega', 'La ciudad es obligatoria para envíos.')
        return datos


class PagosForm(forms.ModelForm):
    """Configuración del cobro en línea (Wompi). Los secretos son de SOLO escritura:
    nunca se muestran; dejarlos en blanco conserva los ya guardados."""

    secreto_integridad = forms.CharField(
        label='Secreto de integridad', required=False, strip=True,
        widget=forms.PasswordInput(render_value=False, attrs={'class': 'form-control', 'autocomplete': 'new-password'}),
    )
    secreto_eventos = forms.CharField(
        label='Secreto de eventos', required=False, strip=True,
        widget=forms.PasswordInput(render_value=False, attrs={'class': 'form-control', 'autocomplete': 'new-password'}),
    )

    class Meta:
        model = TiendaConfig
        fields = ('pago_en_linea', 'wompi_llave_publica', 'pago_manual_permitido', 'minutos_pago')
        widgets = {
            'pago_en_linea': _switch(), 'pago_manual_permitido': _switch(),
            'wompi_llave_publica': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'pub_test_… o pub_prod_…', 'autocomplete': 'off'}),
            'minutos_pago': forms.NumberInput(attrs={'class': 'form-control', 'min': 10, 'max': 240}),
        }

    def clean_wompi_llave_publica(self):
        llave = (self.cleaned_data.get('wompi_llave_publica') or '').strip()
        if llave and not wompi.ambiente_de(llave):
            raise forms.ValidationError('La llave pública debe empezar por pub_test_ (pruebas) o pub_prod_ (producción).')
        return llave

    def clean_minutos_pago(self):
        minutos = self.cleaned_data['minutos_pago']
        if not 10 <= minutos <= 240:
            raise forms.ValidationError('Usa entre 10 y 240 minutos.')
        return minutos

    def clean(self):
        datos = super().clean()
        llave = datos.get('wompi_llave_publica') or ''
        ambiente = wompi.ambiente_de(llave)
        prefijo = {'sandbox': 'test_', 'produccion': 'prod_'}.get(ambiente)
        integridad = datos.get('secreto_integridad') or cifrado.descifrar(self.instance.wompi_secreto_integridad) or ''
        eventos = datos.get('secreto_eventos') or cifrado.descifrar(self.instance.wompi_secreto_eventos) or ''
        if prefijo:
            if integridad and not integridad.startswith(f'{prefijo}integrity_'):
                self.add_error('secreto_integridad', f'Debe empezar por {prefijo}integrity_ (igual ambiente que la llave pública).')
            if eventos and not eventos.startswith(f'{prefijo}events_'):
                self.add_error('secreto_eventos', f'Debe empezar por {prefijo}events_ (igual ambiente que la llave pública).')
        if datos.get('pago_en_linea') and not self.errors:
            faltan = [n for n, v in (('la llave pública', llave), ('el secreto de integridad', integridad),
                                     ('el secreto de eventos', eventos)) if not v]
            if faltan:
                raise forms.ValidationError('Para cobrar en línea falta: ' + ', '.join(faltan) + '.')
        return datos

    def save(self, commit=True):
        config = super().save(commit=False)
        if self.cleaned_data.get('secreto_integridad'):
            config.wompi_secreto_integridad = cifrado.cifrar(self.cleaned_data['secreto_integridad'])
        if self.cleaned_data.get('secreto_eventos'):
            config.wompi_secreto_eventos = cifrado.cifrar(self.cleaned_data['secreto_eventos'])
        config.proveedor_pago = 'wompi'
        if commit:
            config.save()
            if config.pago_en_linea:
                services.metodo_pago_en_linea(config.empresa)
        return config

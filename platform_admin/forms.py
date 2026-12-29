"""
Formularios de `platform_admin` (panel `/superadmin/`, Fase C).

`EmpresaForm` y `AdminUsuarioForm` se usan **juntos** en la vista de
creación (`views.empresa_create`): son dos formularios separados que se
validan y guardan dentro de la misma transacción, no un único
`ModelForm` con campos mezclados, porque representan dos modelos
distintos (`tenants.Empresa` y `accounts.CustomUser`) y así cada uno
puede reutilizarse solo (`EmpresaForm` también sirve, sin cambios, para
`empresa_update`, donde no hay usuario administrador que crear de nuevo).
"""

import secrets
import string

from django import forms
from django.contrib.auth.validators import UnicodeUsernameValidator

from accounts.models import CustomUser
from tenants.models import Empresa, Plan, Suscripcion

from .models import Modulo


def generar_password_temporal(longitud=6):
    """Genera un código de acceso temporal, solo numérico, de 6 dígitos
    (ej. "042817"), usando `secrets` (criptográficamente seguro, a
    diferencia de `random`) — se le entrega una sola vez al
    Superadministrador para que se lo pase al usuario correspondiente.

    Antes generaba una contraseña alfanumérica con símbolos de 12
    caracteres; se simplificó a un código numérico de 6 dígitos porque
    es más fácil de dictar/escribir a mano al entregarlo (por teléfono,
    WhatsApp, etc.) que una contraseña con mayúsculas/minúsculas/símbolos
    mezclados. `set_password()` no pasa por `AUTH_PASSWORD_VALIDATORS`
    (eso solo aplica a los formularios de cambio de contraseña del propio
    usuario), así que un código así de corto y numérico se puede asignar
    sin problema aquí."""
    return ''.join(secrets.choice(string.digits) for _ in range(longitud))


class EmpresaForm(forms.ModelForm):
    """Alta/edición de la Empresa (tenant). No incluye `estado` (se
    cambia solo con las acciones explícitas de suspender/reactivar, para
    que ese cambio quede siempre acompañado del registro de auditoría
    correspondiente, ver `views.empresa_suspender`/`empresa_reactivar`)
    ni `slug`/`fecha_creacion` (automáticos)."""

    class Meta:
        model = Empresa
        fields = (
            'nombre_comercial', 'razon_social', 'nit',
            'direccion', 'ciudad', 'departamento', 'pais',
            'telefono', 'whatsapp', 'email', 'logo',
            'moneda', 'zona_horaria', 'es_principal', 'empresa_principal',
        )
        widgets = {
            'nombre_comercial': forms.TextInput(attrs={'class': 'form-control'}),
            'razon_social': forms.TextInput(attrs={'class': 'form-control'}),
            'nit': forms.TextInput(attrs={'class': 'form-control'}),
            'direccion': forms.TextInput(attrs={'class': 'form-control'}),
            'ciudad': forms.TextInput(attrs={'class': 'form-control'}),
            'departamento': forms.TextInput(attrs={'class': 'form-control'}),
            'pais': forms.TextInput(attrs={'class': 'form-control'}),
            'telefono': forms.TextInput(attrs={'class': 'form-control'}),
            'whatsapp': forms.TextInput(attrs={'class': 'form-control'}),
            'email': forms.EmailInput(attrs={'class': 'form-control'}),
            'logo': forms.ClearableFileInput(attrs={'class': 'form-control'}),
            'moneda': forms.TextInput(attrs={'class': 'form-control'}),
            'zona_horaria': forms.TextInput(attrs={'class': 'form-control'}),
            'es_principal': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
            'empresa_principal': forms.Select(attrs={'class': 'form-select'}),
        }
        help_texts = {
            'es_principal': (
                'Solo una empresa puede ser la principal. Únicamente ella puede '
                'crear catálogo maestro compartido y repartir inventario hacia '
                'otras empresas (ver tenants/PLAN_CATALOGO_MAESTRO_MULTIEMPRESA.md).'
            ),
            'empresa_principal': (
                'Empresa matriz de la que esta es sucursal, solo para agruparlas '
                'visualmente en el panel (ej. "GLT Soluciones" con sus sucursales '
                'Bogotá/Medellín/Cúcuta). No otorga acceso por sí solo — el acceso '
                'real de cada usuario se administra en Usuarios.'
            ),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Nunca ofrecer una empresa como su propia matriz, ni una
        # empresa que a su vez ya sea sucursal de otra (evita cadenas
        # de sucursal-de-sucursal, un grupo siempre tiene un solo nivel).
        qs = Empresa.objects.filter(empresa_principal__isnull=True)
        if self.instance.pk:
            qs = qs.exclude(pk=self.instance.pk)
        self.fields['empresa_principal'].queryset = qs
        self.fields['empresa_principal'].required = False

    def clean_empresa_principal(self):
        matriz = self.cleaned_data['empresa_principal']
        if not matriz or matriz.pk == self.instance.empresa_principal_id:
            return matriz
        if self.instance.pk and self.instance.sucursales.exists():
            raise forms.ValidationError('No se puede convertir una matriz con sucursales en sucursal.')
        matriz = Empresa.objects.select_for_update().get(pk=matriz.pk)
        if matriz.empresa_principal_id:
            raise forms.ValidationError('Selecciona una matriz válida.')
        if matriz.limite_sucursales is not None and matriz.sucursales.count() >= matriz.limite_sucursales:
            raise forms.ValidationError('La matriz alcanzó su límite de sucursales.')
        return matriz

    def clean_nit(self):
        nit = self.cleaned_data['nit']
        existe = Empresa.objects.filter(nit__iexact=nit).exclude(pk=self.instance.pk).exists()
        if existe:
            raise forms.ValidationError('Ya existe una empresa registrada con este NIT.')
        return nit


class AdminUsuarioForm(forms.Form):
    """Datos del usuario administrador que se crea junto con la empresa
    (solo al crear; no se usa para editar una empresa existente)."""

    admin_username = forms.CharField(
        label='Usuario', max_length=150,
        validators=[UnicodeUsernameValidator()],
        widget=forms.TextInput(attrs={'class': 'form-control', 'autocomplete': 'off'}),
    )
    admin_first_name = forms.CharField(
        label='Nombres', max_length=150,
        widget=forms.TextInput(attrs={'class': 'form-control'}),
    )
    admin_last_name = forms.CharField(
        label='Apellidos', max_length=150, required=False,
        widget=forms.TextInput(attrs={'class': 'form-control'}),
    )
    admin_email = forms.EmailField(
        # Obligatorio y único (ver `clean_admin_email`): con el login
        # por correo + OTP (accounts/otp_login.py), el correo es lo
        # único que identifica al usuario para iniciar sesión — sin
        # correo, el administrador de la empresa recién creada no
        # podría entrar nunca al ERP.
        label='Correo electrónico',
        widget=forms.EmailInput(attrs={'class': 'form-control'}),
    )
    admin_telefono = forms.CharField(
        label='Teléfono', max_length=30, required=False,
        widget=forms.TextInput(attrs={'class': 'form-control'}),
    )

    def clean_admin_username(self):
        username = self.cleaned_data['admin_username'].strip()
        if CustomUser.objects.filter(username__iexact=username).exists():
            raise forms.ValidationError('Ya existe un usuario con este nombre de usuario.')
        return username

    def clean_admin_email(self):
        email = self.cleaned_data['admin_email'].strip().lower()
        if CustomUser.objects.filter(email__iexact=email).exists():
            raise forms.ValidationError('Ya existe un usuario con este correo electrónico.')
        return email


class AsignarPlanForm(forms.Form):
    """Plan inicial al crear la empresa (opcional: si se deja vacío, la
    empresa queda sin suscripción y se le asigna un plan después desde
    `empresa_cambiar_plan`)."""

    plan = forms.ModelChoiceField(
        label='Plan inicial', queryset=Plan.objects.filter(activo=True), required=False,
        widget=forms.Select(attrs={'class': 'form-select'}),
        help_text='Opcional. Se puede asignar o cambiar después desde la ficha de la empresa.',
    )
    confirmar_sin_modulos = forms.BooleanField(
        label='Entiendo que la empresa quedará sin ningún módulo activo y quiero continuar de todas formas',
        required=False,
        widget=forms.CheckboxInput(attrs={'class': 'form-check-input'}),
    )


class CambiarPlanForm(forms.ModelForm):
    """Asignar o cambiar el plan de una empresa: crea una fila nueva de
    `Suscripcion` (nunca edita la anterior) para conservar el historial
    completo de planes contratados, tal como documenta
    `tenants.models.Suscripcion`."""

    confirmar_sin_modulos = forms.BooleanField(
        label='Entiendo que la empresa quedará sin ningún módulo activo y quiero continuar de todas formas',
        required=False,
        widget=forms.CheckboxInput(attrs={'class': 'form-check-input'}),
    )

    class Meta:
        model = Suscripcion
        fields = ('plan', 'estado', 'fecha_inicio', 'fecha_fin')
        widgets = {
            'plan': forms.Select(attrs={'class': 'form-select'}),
            'estado': forms.Select(attrs={'class': 'form-select'}),
            'fecha_inicio': forms.DateTimeInput(attrs={'class': 'form-control', 'type': 'datetime-local'}, format='%Y-%m-%dT%H:%M'),
            'fecha_fin': forms.DateTimeInput(attrs={'class': 'form-control', 'type': 'datetime-local'}, format='%Y-%m-%dT%H:%M'),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['plan'].queryset = Plan.objects.filter(activo=True)
        self.fields['fecha_inicio'].input_formats = ['%Y-%m-%dT%H:%M']
        self.fields['fecha_fin'].input_formats = ['%Y-%m-%dT%H:%M']
        self.fields['fecha_fin'].required = False


class MensajePlataformaForm(forms.ModelForm):
    """Alta/edición de un mensaje (pop-up) para los clientes. La imagen se
    valida y reduce aquí (máx. 5 MB subida; JPG/PNG/WEBP/GIF; se guarda
    como WebP de hasta 1000 px)."""

    imagen = forms.FileField(label='Imagen', required=False)
    quitar_imagen = forms.BooleanField(label='Quitar la imagen actual', required=False)
    roles_sel = forms.MultipleChoiceField(
        label='Roles (vacío = todos)', required=False, choices=CustomUser.Roles.choices,
        widget=forms.CheckboxSelectMultiple,
    )

    class Meta:
        from .models import MensajePlataforma
        model = MensajePlataforma
        fields = ['titulo', 'contenido', 'video_url', 'boton_texto', 'boton_url',
                  'todas_las_empresas', 'empresas', 'dias_vigencia']
        widgets = {
            'contenido': forms.Textarea(attrs={'rows': 5}),
            'empresas': forms.SelectMultiple(attrs={'size': 8}),
        }

    MAX_IMAGEN = 5 * 1024 * 1024

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['empresas'].queryset = Empresa.objects.order_by('nombre_comercial')
        self.fields['empresas'].required = False
        if self.instance.pk:
            self.fields['roles_sel'].initial = self.instance.roles_lista
        for nombre, campo in self.fields.items():
            if nombre not in ('todas_las_empresas', 'quitar_imagen', 'roles_sel'):
                campo.widget.attrs.setdefault('class', 'form-select' if nombre == 'empresas' else 'form-control')

    def clean_dias_vigencia(self):
        dias = self.cleaned_data['dias_vigencia']
        if not 1 <= dias <= 365:
            raise forms.ValidationError('Indica entre 1 y 365 días.')
        return dias

    def clean_imagen(self):
        archivo = self.cleaned_data.get('imagen')
        if not archivo:
            return None
        if archivo.size > self.MAX_IMAGEN:
            raise forms.ValidationError('La imagen no puede pesar más de 5 MB.')
        from PIL import Image, UnidentifiedImageError
        try:
            img = Image.open(archivo)
            if img.format not in ('JPEG', 'PNG', 'WEBP', 'GIF'):
                raise forms.ValidationError('Formato no permitido: usa JPG, PNG, WEBP o GIF.')
            img.load()
        except (UnidentifiedImageError, OSError, SyntaxError):
            raise forms.ValidationError('El archivo no es una imagen válida.')
        return img

    def clean_video_url(self):
        url = self.cleaned_data.get('video_url', '')
        if url:
            from .models import MensajePlataforma
            if not url.lower().startswith(('http://', 'https://')) or MensajePlataforma(video_url=url).video is None:
                raise forms.ValidationError('Usa un enlace de YouTube, Vimeo o un archivo .mp4/.webm.')
        return url

    def clean(self):
        datos = super().clean()
        url, texto = datos.get('boton_url', ''), (datos.get('boton_texto') or '').strip()
        if url and not url.lower().startswith(('http://', 'https://')):
            self.add_error('boton_url', 'El enlace debe empezar por http:// o https://')
        if texto and not url:
            self.add_error('boton_url', 'Indica el enlace del botón.')
        if url and not texto:
            datos['boton_texto'] = 'Ver más'
        if not datos.get('todas_las_empresas') and not datos.get('empresas'):
            self.add_error('empresas', 'Elige al menos una empresa o marca "Todas las empresas".')
        if not (datos.get('contenido') or '').strip() and not datos.get('imagen') and not datos.get('video_url') \
                and not (self.instance.pk and self.instance.imagen_datos and not datos.get('quitar_imagen')):
            self.add_error('contenido', 'Escribe un mensaje o agrega una imagen o video.')
        return datos

    def save(self, commit=True):
        obj = super().save(commit=False)
        obj.roles = ','.join(self.cleaned_data.get('roles_sel') or [])
        img = self.cleaned_data.get('imagen')
        if self.cleaned_data.get('quitar_imagen'):
            obj.imagen_datos, obj.imagen_mime = None, ''
        if img is not None:
            import io
            img.thumbnail((1000, 1000))
            if img.mode not in ('RGB', 'RGBA'):
                img = img.convert('RGBA' if 'transparency' in img.info else 'RGB')
            buf = io.BytesIO()
            img.save(buf, 'WEBP', quality=85)
            obj.imagen_datos, obj.imagen_mime = buf.getvalue(), 'image/webp'
        if commit:
            obj.save()
            self.save_m2m()
        return obj


class LimitesForm(forms.Form):
    limite_usuarios = forms.IntegerField(
        label='Usuarios activos', required=False, min_value=1, max_value=2147483647,
        widget=forms.NumberInput(attrs={'class': 'form-control', 'placeholder': 'Según contrato'}),
    )
    limite_sucursales = forms.IntegerField(
        label='Sucursales', required=False, min_value=0, max_value=2147483647,
        widget=forms.NumberInput(attrs={'class': 'form-control', 'placeholder': 'Sin límite'}),
    )

    def __init__(self, empresa, *args, **kwargs):
        super().__init__(*args, initial={k: getattr(empresa, k) for k in self.base_fields}, **kwargs)
        self.empresa = empresa

    def clean(self):
        datos = super().clean()
        usados = {
            'limite_usuarios': CustomUser.objects.filter(empresa=self.empresa, is_active=True, is_superuser=False).count(),
            'limite_sucursales': self.empresa.sucursales.count(),
        }
        for campo, cantidad in usados.items():
            if campo not in self.data:
                self.add_error(campo, 'Envía ambos límites.')
            elif datos.get(campo) is not None and datos[campo] < cantidad:
                self.add_error(campo, f'Ya hay {cantidad} en uso. El límite debe cubrirlos.')
        return datos

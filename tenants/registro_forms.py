from django import forms
from django.contrib.auth.forms import UsernameField
from django.contrib.auth.password_validation import validate_password
from django.contrib.auth.validators import UnicodeUsernameValidator

from accounts.models import CustomUser

from .models import Empresa
from .services import MOTIVOS_REGISTRO


class RegistroEmpresaForm(forms.ModelForm):
    ciudad = forms.CharField(max_length=100)
    telefono = forms.CharField(label='Teléfono', max_length=30)
    nombres = forms.CharField(max_length=150)
    apellidos = forms.CharField(max_length=150)
    correo = forms.EmailField(label='Correo electrónico', max_length=254)
    usuario = UsernameField(max_length=150, validators=[UnicodeUsernameValidator()])
    password = forms.CharField(
        label='Contraseña', strip=False, max_length=256,
        widget=forms.PasswordInput(attrs={'autocomplete': 'new-password'}),
    )
    confirmacion = forms.CharField(
        label='Confirma tu contraseña', strip=False, max_length=256,
        widget=forms.PasswordInput(attrs={'autocomplete': 'new-password'}),
    )
    motivos = forms.MultipleChoiceField(
        label='¿Para qué necesitas el sistema?', choices=MOTIVOS_REGISTRO,
        widget=forms.CheckboxSelectMultiple,
    )
    detalles = forms.CharField(
        label='Cuéntanos más', required=False, max_length=2000,
        widget=forms.Textarea(attrs={'rows': 3}),
    )
    terminos = forms.BooleanField(label='Acepto los términos y condiciones')
    tratamiento = forms.BooleanField(label='Acepto la política de tratamiento de datos')
    recibir_actualizaciones = forms.BooleanField(label='Quiero recibir actualizaciones de GLT Cloud', required=False)
    sitio_web = forms.CharField(
        required=False, widget=forms.TextInput(attrs={'tabindex': -1, 'autocomplete': 'off'}),
    )

    class Meta:
        model = Empresa
        fields = ('nombre_comercial', 'nit', 'ciudad', 'telefono')

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            if not isinstance(field.widget, (forms.CheckboxInput, forms.CheckboxSelectMultiple)):
                field.widget.attrs['class'] = 'form-control'
        ayudas = {
            'nombre_comercial': ('Ej. Mi Empresa SAS', 'organization'),
            'nit': ('Ej. 900123456-7', 'off'), 'ciudad': ('Ej. Bogotá', 'address-level2'),
            'telefono': ('Ej. +57 300 123 4567', 'tel'), 'nombres': ('Ej. Juan', 'given-name'),
            'apellidos': ('Ej. Pérez', 'family-name'), 'correo': ('Ej. juan@empresa.com', 'email'),
            'usuario': ('Ej. juan.perez', 'username'), 'password': ('Crea una contraseña', 'new-password'),
            'confirmacion': ('Repite tu contraseña', 'new-password'),
            'detalles': ('Cuéntanos más sobre tu negocio...', 'off'),
        }
        for nombre, (placeholder, autocomplete) in ayudas.items():
            if nombre not in self.fields:
                continue
            self.fields[nombre].widget.attrs.update(placeholder=placeholder, autocomplete=autocomplete)
        self.fields['telefono'].widget.attrs["inputmode"] = "tel"

    def validate_unique(self):
        # El servicio valida la identidad dentro de la transacción. La vista
        # usa la misma respuesta pública tanto si se crea como si ya existe.
        pass

    def propietario(self):
        datos = self.cleaned_data
        return CustomUser(
            username=datos.get('usuario', ''), first_name=datos.get('nombres', ''),
            last_name=datos.get('apellidos', ''), email=datos.get('correo', '').lower(),
        )

    def clean(self):
        datos = super().clean()
        if datos.get('password') and datos.get('confirmacion'):
            if datos['password'] != datos['confirmacion']:
                self.add_error('confirmacion', 'Las contraseñas no coinciden.')
            else:
                try:
                    validate_password(datos['password'], self.propietario())
                except forms.ValidationError as error:
                    self.add_error('password', error)
        return datos


class RegistroGoogleForm(RegistroEmpresaForm):
    # Solo se construye con el perfil verificado guardado en la sesión.
    password = None
    confirmacion = None

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['correo'].disabled = True


class VerificarRegistroForm(forms.Form):
    password = forms.CharField(
        label='Contraseña que elegiste al registrarte', strip=False, max_length=256,
        widget=forms.PasswordInput(attrs={'class': 'form-control', 'autocomplete': 'current-password'}),
    )


class VerificarCodigoRegistroForm(VerificarRegistroForm):
    codigo = forms.RegexField(
        regex=r'^[0-9]{6}$', label='Código de verificación', max_length=6,
        widget=forms.TextInput(attrs={
            'class': 'form-control', 'autocomplete': 'one-time-code', 'inputmode': 'numeric',
        }),
    )

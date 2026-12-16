"""
Formularios de la app accounts.
"""

import re

from django import forms
from django.contrib.auth.forms import AuthenticationForm, SetPasswordForm, UserCreationForm

from .models import CustomUser


class LoginForm(AuthenticationForm):
    """Formulario de inicio de sesión con estilos Bootstrap."""

    username = forms.CharField(
        widget=forms.TextInput(attrs={
            'class': 'form-control form-control-lg',
            'placeholder': 'Usuario',
            'autofocus': True,
        })
    )
    password = forms.CharField(
        widget=forms.PasswordInput(attrs={
            'class': 'form-control form-control-lg',
            'placeholder': 'Contraseña',
        })
    )


class EmailLoginForm(forms.Form):
    """Paso 1 del login: únicamente el correo electrónico (sin
    contraseña, sin NIT — ver `accounts.views.login_view` y
    `accounts/otp_login.py`). La resolución del usuario a partir del
    correo, sin revelar si existe o no, la hace la vista/servicio, no
    este formulario: aquí solo se valida el formato."""

    email = forms.EmailField(
        label='Correo electrónico',
        widget=forms.EmailInput(attrs={
            'class': 'form-control form-control-lg',
            'placeholder': 'tucorreo@empresa.com',
            'autofocus': True,
            'autocomplete': 'email',
        }),
    )


class LoginIdentificadorForm(forms.Form):
    """Login con clave: un único campo que acepta **nombre de usuario o
    correo electrónico** (ver `accounts.views.login_view` y
    `accounts.otp_login.resolver_usuario_por_identificador`). Aquí solo
    se valida que no venga vacío; decidir si es usuario o correo, y a
    quién corresponde, lo hace la vista/servicio sin revelar si existe."""

    identificador = forms.CharField(
        label='Usuario o correo electrónico',
        max_length=254,
        strip=True,
        widget=forms.TextInput(attrs={
            'class': 'form-control form-control-lg',
            'placeholder': 'Usuario o correo electrónico',
            'autofocus': True,
            'autocomplete': 'username',
            'autocapitalize': 'none',
            'spellcheck': 'false',
        }),
    )


class VerificarOTPLoginForm(forms.Form):
    """Paso 2 del login: código de 6 dígitos recibido por correo, más
    el checkbox opcional "No volver a solicitar código en este
    dispositivo" (ver `accounts/otp_login.py`)."""

    codigo = forms.CharField(
        label='Código de verificación',
        max_length=6,
        min_length=6,
        widget=forms.TextInput(attrs={
            'class': 'form-control form-control-lg text-center erp-codigo-input',
            'inputmode': 'numeric',
            'autocomplete': 'one-time-code',
            'placeholder': '000000',
            'maxlength': '6',
            'autofocus': True,
        }),
    )
    confiar_dispositivo = forms.BooleanField(
        label='No volver a solicitar código en este dispositivo',
        required=False,
        widget=forms.CheckboxInput(attrs={'class': 'form-check-input'}),
    )


class UserCreateForm(UserCreationForm):
    """Formulario para crear nuevos usuarios (uso administrativo).

    `email` es obligatorio y único en toda la plataforma (sin
    distinguir mayúsculas): desde el login por correo + OTP (ver
    `accounts/otp_login.py`), el correo es lo único que identifica al
    usuario para iniciar sesión — un correo repetido entre dos
    usuarios haría imposible saber a cuál de los dos enviarle el
    código."""

    class Meta:
        model = CustomUser
        fields = ('username', 'first_name', 'last_name', 'email',
                  'telefono', 'role', 'es_dueno', 'is_active')

    def __init__(self, *args, puede_asignar_dueno=False, **kwargs):
        super().__init__(*args, **kwargs)
        # Solo el Dueño puede nombrar o quitar al Dueño.
        if not puede_asignar_dueno:
            self.fields.pop('es_dueno', None)
        self.fields['email'].required = True
        self.fields['role'].choices = [
            (valor, etiqueta) for valor, etiqueta in self.fields['role'].choices if valor != CustomUser.Roles.MESERO
        ]
        for nombre, campo in self.fields.items():
            if isinstance(campo.widget, forms.CheckboxInput):
                campo.widget.attrs['class'] = 'form-check-input'
            else:
                campo.widget.attrs['class'] = 'form-control'

    def clean_email(self):
        email = self.cleaned_data['email'].strip().lower()
        if CustomUser.objects.filter(email__iexact=email).exists():
            raise forms.ValidationError('Ya existe un usuario con este correo electrónico.')
        return email


class CodigoTOTPForm(forms.Form):
    """Un solo campo: el código de 6 dígitos generado por la app
    autenticadora (Google Authenticator, Microsoft Authenticator,
    Authy, 2FAS, Aegis...). Se usa tanto para confirmar la activación
    del 2FA como para el paso 2 del inicio de sesión."""

    codigo = forms.CharField(
        label='Código de verificación',
        max_length=6,
        min_length=6,
        widget=forms.TextInput(attrs={
            'class': 'form-control form-control-lg text-center erp-codigo-input',
            'inputmode': 'numeric',
            'autocomplete': 'one-time-code',
            'placeholder': '000000',
            'maxlength': '6',
            'autofocus': True,
        }),
    )


class VerificarLoginForm(forms.Form):
    """Pantalla de verificación en dos pasos del login: acepta el
    código de 6 dígitos de la app autenticadora **o** un código de
    recuperación (formato XXXX-XXXX) en el mismo campo — ver
    `accounts.views.verificar_totp_login`, que decide cuál de los dos
    validar según el formato ingresado."""

    codigo = forms.CharField(
        label='Código',
        max_length=9,
        widget=forms.TextInput(attrs={
            'class': 'form-control form-control-lg text-center erp-codigo-input',
            'inputmode': 'text',
            'autocomplete': 'one-time-code',
            'placeholder': '000000',
            'maxlength': '9',
            'autofocus': True,
        }),
    )


class UserUpdateForm(forms.ModelForm):
    """Formulario para editar usuarios existentes (sin cambio de
    contraseña). `email` obligatorio y único — mismo motivo que
    `UserCreateForm.clean_email`."""

    class Meta:
        model = CustomUser
        fields = ('username', 'first_name', 'last_name', 'email',
                  'telefono', 'role', 'es_dueno', 'is_active')

    def __init__(self, *args, puede_asignar_dueno=False, **kwargs):
        super().__init__(*args, **kwargs)
        # Solo el Dueño puede nombrar o quitar al Dueño.
        if not puede_asignar_dueno:
            self.fields.pop('es_dueno', None)
        self.fields['email'].required = True
        for nombre, campo in self.fields.items():
            if isinstance(campo.widget, forms.CheckboxInput):
                campo.widget.attrs['class'] = 'form-check-input'
            else:
                campo.widget.attrs['class'] = 'form-control'

    def clean_email(self):
        email = self.cleaned_data['email'].strip().lower()
        if CustomUser.objects.filter(email__iexact=email).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError('Ya existe un usuario con este correo electrónico.')
        return email


class CambioPasswordObligatorioForm(SetPasswordForm):
    """Formulario de la pantalla bloqueante que se muestra cuando
    `usuario.debe_cambiar_password` es `True` (ver
    `accounts/middleware.py`): al usuario se le asignó una contraseña
    temporal de 6 dígitos (creación de empresa o reseteo desde el panel
    del Superadministrador, ver `platform_admin/views.py`) y debe fijar
    su propia contraseña antes de ver cualquier otra pantalla del ERP.

    Extiende `SetPasswordForm` (ya trae `new_password1`/`new_password2`
    con la comparación de "confirmar contraseña" resuelta y corre los
    `AUTH_PASSWORD_VALIDATORS` del proyecto, entre ellos
    `MinimumLengthValidator` = 8 caracteres) y le suma, en
    `clean_new_password1`, la regla explícita del requerimiento: la
    contraseña nueva debe combinar letras y números, no solo cumplir un
    largo mínimo.
    """

    new_password1 = forms.CharField(
        label='Nueva contraseña',
        strip=False,
        widget=forms.PasswordInput(attrs={
            'class': 'form-control form-control-lg',
            'placeholder': 'Mínimo 8 caracteres, con letras y números',
            'autocomplete': 'new-password',
            'autofocus': True,
        }),
        help_text='Debe tener mínimo 8 caracteres e incluir al menos una letra y un número.',
    )
    new_password2 = forms.CharField(
        label='Confirmar contraseña',
        strip=False,
        widget=forms.PasswordInput(attrs={
            'class': 'form-control form-control-lg',
            'placeholder': 'Repite la contraseña',
            'autocomplete': 'new-password',
        }),
    )

    def clean_new_password1(self):
        # `SetPasswordForm` no define `clean_new_password1` (solo valida
        # en `clean_new_password2`, donde compara contra `new_password1`
        # y corre `AUTH_PASSWORD_VALIDATORS`), así que aquí se valida
        # directamente sobre `cleaned_data` en vez de llamar a `super()`.
        password = self.cleaned_data.get('new_password1')
        if password:
            if len(password) < 8:
                raise forms.ValidationError('La contraseña debe tener mínimo 8 caracteres.')
            if not re.search(r'[A-Za-z]', password):
                raise forms.ValidationError('La contraseña debe incluir al menos una letra.')
            if not re.search(r'[0-9]', password):
                raise forms.ValidationError('La contraseña debe incluir al menos un número.')
        return password

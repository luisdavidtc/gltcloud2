from django import forms

from .models import ModuloProtegido


class CodigoVerificacionForm(forms.Form):
    """Formulario de un solo campo: el código de 6 dígitos recibido por
    correo. Se valida vía AJAX (`security:validar_codigo`), no como un
    formulario Django clásico con recarga de página."""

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
        }),
    )


class ModuloProtegidoForm(forms.ModelForm):
    """Formulario de la pantalla Seguridad > Configuración de
    seguridad: solo permite alternar si un módulo pide token o no."""

    class Meta:
        model = ModuloProtegido
        fields = ['requiere_token']
        widgets = {
            'requiere_token': forms.CheckboxInput(attrs={
                'class': 'form-check-input erp-toggle-modulo',
                'role': 'switch',
            }),
        }

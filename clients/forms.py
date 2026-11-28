"""
Formularios de la app clients.

Entrega 2 del plan multiempresa: `empresa` no se agregó a `fields` (la
interfaz no cambia); el formulario recibe la empresa actual por fuera
(`empresa=...`, la pasa la vista) y valida a mano que el documento no se
repita *dentro de esa empresa*, igual que se hizo en
`inventory/forms.py` para código/nombre.

Fase catálogo maestro: se agregan `alcance` y `empresas_seleccionadas`
para que la matriz pueda decidir si el cliente se ve solo aquí, en
sucursales seleccionadas o en todas las del grupo.
"""

import re

from django import forms

from tenants.models import Alcance, Empresa

from .models import Client


ABREVIATURAS_DIRECCION = {
    'avenida carrera': 'AK',
    'avenida calle': 'AC',
    'carrera': 'CR',
    'calle': 'CL',
    'apartamento': 'AP',
    'interior': 'IN',
    'cr': 'CR',
    'cl': 'CL',
    'ap': 'AP',
    'in': 'IN',
    'ak': 'AK',
    'ac': 'AC',
}
TERMINOS_DIRECCION = re.compile(
    r'\b(?:avenida\s+carrera|avenida\s+calle|carrera|calle|apartamento|interior|cr|cl|ap|in|ak|ac)\b',
    re.IGNORECASE,
)


def normalizar_direccion(valor):
    direccion = ' '.join(valor.replace('#', ' ').replace('＃', ' ').split()).title()
    return TERMINOS_DIRECCION.sub(
        lambda termino: ABREVIATURAS_DIRECCION[termino.group().lower()], direccion,
    )


class ClientForm(forms.ModelForm):
    """Formulario para crear y editar clientes.

    Se reutiliza tal cual en el modal rápido del POS (ver
    `clients:client_create_ajax`): los únicos campos obligatorios son
    `documento` y `nombre` (razón social en Persona Jurídica); todo lo
    demás es opcional.

    `alcance` / `empresas_seleccionadas` solo tienen efecto real si
    `puede_compartir_catalogo(request)` es True; la vista valida en backend.
    """

    alcance = forms.ChoiceField(
        label='Disponible para',
        choices=Alcance.choices,
        initial=Alcance.PROPIO,
        required=False,
        widget=forms.RadioSelect(attrs={'class': 'erp-radio-alcance'}),
        help_text=(
            'Solo esta empresa: el cliente no se ve en otras sucursales. '
            'Empresas seleccionadas: eliges en cuáles. '
            'Todas las empresas: se habilita en todas las sucursales del grupo.'
        ),
    )
    empresas_seleccionadas = forms.ModelMultipleChoiceField(
        label='Sucursales',
        queryset=Empresa.objects.none(),
        required=False,
        widget=forms.CheckboxSelectMultiple(attrs={'class': 'erp-checkbox-empresas'}),
        help_text='Marca las sucursales donde este cliente debe estar disponible.',
    )

    def __init__(self, *args, empresa=None, empresas_disponibles=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.empresa = empresa or getattr(self.instance, 'empresa', None)
        self.fields['apellido'].required = False
        self.fields['digito_verificacion'].required = False
        self.fields['telefono'].required = False
        self.fields['celular'].required = False
        self.fields['email'].required = False
        self.fields['ciudad'].required = False
        self.fields['direccion'].required = False
        self.fields['observaciones'].required = False

        self.fields['empresas_seleccionadas'].queryset = (
            empresas_disponibles if empresas_disponibles is not None
            else Empresa.objects.none()
        )

        if self.instance.pk:
            self.fields['alcance'].initial = self.instance.alcance
            self.fields['empresas_seleccionadas'].initial = self.instance.disponibilidad.exclude(
                empresa=self.empresa
            ).values_list('empresa_id', flat=True)

    class Meta:
        model = Client
        fields = (
            'tipo_persona', 'tipo_identificacion', 'documento', 'digito_verificacion',
            'nombre', 'apellido',
            'email', 'telefono', 'celular', 'ciudad', 'direccion', 'observaciones',
        )
        widgets = {
            'tipo_persona': forms.RadioSelect(attrs={'class': 'erp-radio-tipo-persona'}),
            'tipo_identificacion': forms.Select(attrs={'class': 'form-select'}),
            'documento': forms.TextInput(attrs={
                'class': 'form-control', 'inputmode': 'numeric', 'pattern': '[0-9]+',
            }),
            'digito_verificacion': forms.TextInput(attrs={
                'class': 'form-control',
                'maxlength': '1',
                'id': 'id_digito_verificacion',
            }),
            'nombre': forms.TextInput(attrs={'class': 'form-control'}),
            'apellido': forms.TextInput(attrs={'class': 'form-control'}),
            'telefono': forms.TextInput(attrs={'class': 'form-control'}),
            'celular': forms.TextInput(attrs={'class': 'form-control'}),
            'email': forms.EmailInput(attrs={'class': 'form-control'}),
            'ciudad': forms.TextInput(attrs={'class': 'form-control'}),
            'direccion': forms.TextInput(attrs={'class': 'form-control'}),
            'observaciones': forms.Textarea(attrs={'class': 'form-control', 'rows': 2}),
        }
        help_texts = {
            'documento': 'Ingrese solo números.',
            'digito_verificacion': 'Dígito de verificación del NIT.',
            'nombre': 'Nombre completo (Persona Natural) o razón social (Persona Jurídica).',
        }

    def clean(self):
        datos = super().clean()
        for campo in ('nombre', 'apellido'):
            if datos.get(campo):
                datos[campo] = datos[campo].upper()
        if datos.get('ciudad'):
            datos['ciudad'] = datos['ciudad'].title()
        if datos.get('direccion'):
            datos['direccion'] = normalizar_direccion(datos['direccion'])
        if datos.get('observaciones'):
            texto = datos['observaciones']
            datos['observaciones'] = texto[:1].upper() + texto[1:]
        return datos

    def clean_documento(self):
        documento = self.cleaned_data['documento']
        if not re.fullmatch(r'[0-9]+', documento):
            raise forms.ValidationError('El documento solo puede contener números.')
        if self.empresa:
            existe = (
                Client.objects.filter(empresa=self.empresa, documento__iexact=documento)
                .exclude(pk=self.instance.pk)
                .exists()
            )
            if existe:
                raise forms.ValidationError('Ya existe un cliente con este documento.')
        return documento

"""
Formularios de la app providers.

Entrega 2 del plan multiempresa: `empresa` no se agregó a `fields` (la
interfaz no cambia); el formulario recibe la empresa actual por fuera
(`empresa=...`, la pasa la vista) y valida a mano que el NIT no se repita
*dentro de esa empresa*, igual que se hizo en `clients/forms.py` para
documento.
"""

from django import forms

from .models import Proveedor


class ProveedorForm(forms.ModelForm):
    """Formulario para crear y editar proveedores."""

    def __init__(self, *args, empresa=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.empresa = empresa or getattr(self.instance, 'empresa', None)

    class Meta:
        model = Proveedor
        fields = (
            'razon_social', 'nombre_comercial', 'nit', 'documento',
            'persona_contacto', 'cargo_contacto',
            'telefono', 'celular', 'whatsapp', 'correo',
            'direccion', 'ciudad', 'departamento', 'pais', 'pagina_web',
            'estado', 'observaciones',
        )
        widgets = {
            'razon_social': forms.TextInput(attrs={'class': 'form-control'}),
            'nombre_comercial': forms.TextInput(attrs={'class': 'form-control'}),
            'nit': forms.TextInput(attrs={'class': 'form-control'}),
            'documento': forms.TextInput(attrs={'class': 'form-control'}),
            'persona_contacto': forms.TextInput(attrs={'class': 'form-control'}),
            'cargo_contacto': forms.TextInput(attrs={'class': 'form-control'}),
            'telefono': forms.TextInput(attrs={'class': 'form-control'}),
            'celular': forms.TextInput(attrs={'class': 'form-control'}),
            'whatsapp': forms.TextInput(attrs={'class': 'form-control'}),
            'correo': forms.EmailInput(attrs={'class': 'form-control'}),
            'direccion': forms.TextInput(attrs={'class': 'form-control'}),
            'ciudad': forms.TextInput(attrs={'class': 'form-control'}),
            'departamento': forms.TextInput(attrs={'class': 'form-control'}),
            'pais': forms.TextInput(attrs={'class': 'form-control'}),
            'pagina_web': forms.URLInput(attrs={'class': 'form-control', 'placeholder': 'https://'}),
            'estado': forms.Select(attrs={'class': 'form-select'}),
            'observaciones': forms.Textarea(attrs={'class': 'form-control', 'rows': 3}),
        }
        help_texts = {
            'nit': 'Ingrese la cédula o NIT sin puntos ni comas.',
        }

    def clean_razon_social(self):
        return self.cleaned_data['razon_social'].upper()

    def clean_nombre_comercial(self):
        return self.cleaned_data['nombre_comercial'].upper()

    def clean_nit(self):
        nit = self.cleaned_data['nit']
        if self.empresa:
            existe = (
                Proveedor.objects.filter(empresa=self.empresa, nit__iexact=nit)
                .exclude(pk=self.instance.pk)
                .exists()
            )
            if existe:
                raise forms.ValidationError('Ya existe un proveedor con este NIT/RUT.')
        return nit


class ProveedorRapidoForm(ProveedorForm):
    """Alta rápida de proveedor desde el modal (mismos campos esenciales y
    misma validación que `ProveedorForm`, incluida la unicidad del NIT por
    empresa). El resto de campos conserva sus valores por defecto del modelo
    (estado activo, país Colombia)."""

    class Meta(ProveedorForm.Meta):
        fields = (
            'razon_social', 'nombre_comercial', 'nit', 'documento', 'persona_contacto',
            'telefono', 'celular', 'correo', 'ciudad', 'direccion',
        )


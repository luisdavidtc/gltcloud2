import re

from django import forms

from company.forms import CompanyForm


class DatosEmpresaForm(CompanyForm):
    nit_confirmado = forms.BooleanField(label='Confirmo que el NIT es correcto')

    class Meta(CompanyForm.Meta):
        fields = (
            'nombre_comercial', 'razon_social', 'nit', 'tipo_empresa', 'regimen_tributario', 'responsable_iva',
            'actividad_economica', 'telefono', 'correo', 'direccion', 'pais', 'departamento', 'municipio', 'moneda',
        )

    def __init__(self, *args, nit_asignado, **kwargs):
        self.nit_asignado = nit_asignado
        super().__init__(*args, **kwargs)
        for nombre in tuple(self.fields):
            if nombre not in (*self.Meta.fields, 'nit_confirmado'):
                self.fields.pop(nombre)
        self.fields['nit'].disabled = True
        self.initial['nit'] = nit_asignado
        for campo in ('razon_social', 'telefono', 'correo', 'direccion', 'pais', 'departamento', 'municipio',
                      'tipo_empresa', 'regimen_tributario'):
            self.fields[campo].required = True
        numero, separador, verificador = nit_asignado.strip().partition('-')
        digitos = numero.replace('.', '').replace(' ', '')
        self.dv = None
        if re.fullmatch(r'[0-9]{1,15}', digitos):
            pesos = (3, 7, 13, 17, 19, 23, 29, 37, 41, 43, 47, 53, 59, 67, 71)
            resto = sum(int(n) * peso for n, peso in zip(reversed(digitos), pesos)) % 11
            self.dv = resto if resto < 2 else 11 - resto
        self.nit_valido = self.dv is not None and (not separador or verificador == str(self.dv))
        if self.dv is not None:
            self.fields['nit'].help_text = f'Dígito de verificación calculado: {self.dv}.'

    def clean_nit(self):
        if not self.nit_valido:
            raise forms.ValidationError('El NIT asignado es inválido. Pide al superadministrador que lo corrija.')
        return self.nit_asignado

    def clean(self):
        # Se editan solo los campos de este paso, sin tocar interruptores contables.
        return forms.ModelForm.clean(self)


class MesasInicialesForm(forms.Form):
    zona = forms.CharField(label='Zona', max_length=60)
    cantidad = forms.IntegerField(label='Cantidad de mesas', min_value=1, max_value=100)
    capacidad = forms.IntegerField(label='Personas por mesa', min_value=1, max_value=99)


class FechaCorteForm(forms.Form):
    fecha_corte = forms.DateField(label='Fecha de corte', widget=forms.DateInput(attrs={'type': 'date'}))

    def clean_fecha_corte(self):
        from django.utils import timezone

        fecha = self.cleaned_data['fecha_corte']
        if fecha > timezone.localdate():
            raise forms.ValidationError('La fecha de corte no puede estar en el futuro.')
        return fecha

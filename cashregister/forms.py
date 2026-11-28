"""
Formularios de la app cashregister.
"""

from django import forms

from .models import CashMovement, CashSession


from .denominations import DENOMINACIONES, calcular_arqueo


class CantidadEnteraField(forms.IntegerField):
    def to_python(self, value):
        import re
        if value not in self.empty_values and not re.fullmatch(r'[0-9]{1,9}', str(value)):
            raise forms.ValidationError('Escribe un número entero mayor o igual a cero, sin decimales.')
        return super().to_python(value)


class ArqueoForm(forms.Form):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for d in DENOMINACIONES:
            self.fields[f'cantidad_{d}'] = CantidadEnteraField(
                min_value=0, initial=0, label=f'${d:,}',
                widget=forms.NumberInput(attrs={'min': '0', 'step': '1', 'class': 'form-control'}),
            )

    def clean(self):
        data = super().clean()
        if not self.errors:
            try:
                self.cantidades, self.total = calcular_arqueo({str(d): data[f'cantidad_{d}'] for d in DENOMINACIONES})
            except ValueError as error:
                raise forms.ValidationError(str(error))
        return data


class CashSessionOpenForm(ArqueoForm):
    observaciones = forms.CharField(required=False, max_length=2000, widget=forms.Textarea)

    def save(self, commit=True):
        sesion = CashSession(
            saldo_inicial=self.total, apertura_denominaciones=self.cantidades,
            observaciones=self.cleaned_data.get('observaciones', ''),
        )
        if commit:
            sesion.save()
        return sesion


class CashSessionCloseForm(ArqueoForm):
    modo_arqueo = forms.ChoiceField(
        label='Cómo registrar el efectivo',
        choices=(('directo', 'Ingresar total en efectivo'), ('denominaciones', 'Contar billetes y monedas')),
        required=False, initial='directo',
        widget=forms.Select(attrs={'class': 'form-select', 'data-arqueo-modo': ''}),
    )
    total_efectivo = forms.DecimalField(
        label='Total en efectivo contado', min_value=0, max_digits=12, decimal_places=2,
        required=False,
        widget=forms.NumberInput(attrs={'class': 'form-control', 'data-arqueo-manual': '', 'step': '0.01'}),
    )

    def __init__(self, *args, exigir_denominaciones=False, **kwargs):
        super().__init__(*args, **kwargs)
        self.es_directo = not exigir_denominaciones and (
            not self.is_bound or self.data.get(self.add_prefix('modo_arqueo')) == 'directo'
        )
        if exigir_denominaciones:
            self.fields['modo_arqueo'].choices = [('denominaciones', 'Contar billetes y monedas')]
            self.fields['modo_arqueo'].initial = 'denominaciones'
        if self.es_directo:
            for denominacion in DENOMINACIONES:
                self.fields[f'cantidad_{denominacion}'].disabled = True
            self.fields['total_efectivo'].required = True
        else:
            self.fields['modo_arqueo'].initial = 'denominaciones'
            self.fields['total_efectivo'].disabled = True

    def clean(self):
        if not self.es_directo:
            return super().clean()
        data = forms.Form.clean(self)
        self.cantidades = None
        self.total = data.get('total_efectivo')
        return data


class CashMovementForm(forms.ModelForm):
    """Formulario del modal 'Nuevo Movimiento'. La sesión y el usuario
    se asignan en la vista (no vienen del formulario), igual que
    `CashSessionOpenForm` hace con el usuario."""

    class Meta:
        model = CashMovement
        fields = ('tipo', 'concepto', 'descripcion', 'valor', 'observaciones')
        widgets = {
            'tipo': forms.Select(attrs={
                'class': 'form-select', 'id': 'id_tipo_movimiento',
            }),
            'concepto': forms.TextInput(attrs={
                'class': 'form-control', 'id': 'id_concepto_movimiento',
                'placeholder': 'Ej: Pago de servicios, Retiro parcial...', 'maxlength': 150,
            }),
            'descripcion': forms.Textarea(attrs={
                'class': 'form-control', 'rows': 2, 'id': 'id_descripcion_movimiento',
                'placeholder': 'Opcional',
            }),
            'valor': forms.NumberInput(attrs={
                'class': 'form-control', 'step': '0.01', 'min': '0.01',
                'id': 'id_valor_movimiento', 'placeholder': '0.00',
            }),
            'observaciones': forms.Textarea(attrs={
                'class': 'form-control', 'rows': 2, 'id': 'id_observaciones_movimiento',
                'placeholder': 'Opcional',
            }),
        }

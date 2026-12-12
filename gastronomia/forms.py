from django import forms

from .models import Modalidad


class ConfiguracionForm(forms.Form):
    modalidades = forms.MultipleChoiceField(
        label='Modalidades de atención', choices=Modalidad.choices, widget=forms.CheckboxSelectMultiple,
    )

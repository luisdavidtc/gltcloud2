from django import forms
from django.utils import timezone

from .models import CuponDescuento


class CuponDescuentoForm(forms.ModelForm):
    class Meta:
        model = CuponDescuento
        fields = (
            'codigo', 'activo', 'porcentaje', 'valor_fijo', 'inicia_en', 'vence_en',
            'compra_minima', 'descuento_maximo', 'max_usos', 'max_usos_cliente', 'categoria', 'producto',
        )
        widgets = {
            campo: forms.DateTimeInput(format='%Y-%m-%dT%H:%M', attrs={'type': 'datetime-local'})
            for campo in ('inicia_en', 'vence_en')
        }

    def clean_codigo(self):
        from .cupones import normalizar_codigo

        try:
            codigo = normalizar_codigo(self.cleaned_data['codigo'])
        except ValueError as exc:
            raise forms.ValidationError(str(exc)) from exc
        if self.instance.usos and codigo != self.instance.codigo:
            raise forms.ValidationError('El código de un cupón usado debe conservarse para auditoría.')
        return codigo

    def __init__(self, *args, empresa, **kwargs):
        super().__init__(*args, **kwargs)
        self.instance.empresa = empresa
        for campo in ('producto', 'categoria'):
            self.fields[campo].queryset = self.fields[campo].queryset.filter(empresa=empresa)
        for campo in self.fields.values():
            if isinstance(campo.widget, forms.CheckboxInput):
                clase = 'form-check-input'
            elif isinstance(campo.widget, forms.Select):
                clase = 'form-select form-select-sm'
            else:
                clase = 'form-control form-control-sm'
            campo.widget.attrs['class'] = clase
        for campo in ('inicia_en', 'vence_en'):
            fecha = self.initial.get(campo)
            if fecha and timezone.is_aware(fecha):
                self.initial[campo] = timezone.localtime(fecha)

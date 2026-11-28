from django import forms
from django.forms import inlineformset_factory, BaseInlineFormSet
from django.utils import timezone
from clients.models import Client
from inventory.models import Product
from .models import Cotizacion, DetalleCotizacion

class CotizacionForm(forms.ModelForm):
    class Meta:
        model = Cotizacion
        fields = ['cliente', 'fecha_validez', 'descuento_porcentaje', 'observaciones']
        widgets = {'fecha_validez': forms.DateInput(format='%Y-%m-%d', attrs={'type':'date'}),
                   'observaciones': forms.Textarea(attrs={'rows':2})}
    def __init__(self, *args, empresa, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['cliente'].queryset = Client.objects.filter(disponibilidad__empresa=empresa, disponibilidad__activo=True).distinct()
        for field in self.fields.values(): field.widget.attrs['class'] = 'form-control'
    def clean_fecha_validez(self):
        fecha = self.cleaned_data['fecha_validez']
        if fecha < timezone.localdate(): raise forms.ValidationError('La validez no puede estar en el pasado.')
        return fecha

class DetalleForm(forms.ModelForm):
    class Meta:
        model = DetalleCotizacion
        fields = ['producto', 'cantidad', 'precio_unitario']
    def __init__(self, *args, empresa, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['producto'].queryset = Product.objects.filter(disponibilidad__empresa=empresa, disponibilidad__activo=True).distinct()
        for field in self.fields.values(): field.widget.attrs['class'] = 'form-control'

class DetallesBase(BaseInlineFormSet):
    def clean(self):
        super().clean()
        if any(self.errors): return
        productos = []
        for form in self.forms:
            datos = form.cleaned_data
            if datos and not datos.get('DELETE'):
                producto = datos.get('producto')
                if producto:
                    if producto.pk in productos: raise forms.ValidationError('Combina las cantidades de un mismo producto en una sola fila.')
                    productos.append(producto.pk)
        if not productos: raise forms.ValidationError('Agrega al menos un producto.')

DetalleFormSet = inlineformset_factory(Cotizacion, DetalleCotizacion, form=DetalleForm,
    formset=DetallesBase, extra=1, can_delete=True, min_num=1, validate_min=True,
    max_num=100, validate_max=True, absolute_max=110)

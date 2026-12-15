from decimal import Decimal

from django import forms
from django.forms import formset_factory

from inventory.models import ExistenciaBodega, ProductoEmpresa, UnidadMedida

from .lotes import existencias_de
from .models import Clasificacion, LoteGastronomico, Modalidad


class ConfiguracionForm(forms.Form):
    modalidades = forms.MultipleChoiceField(
        label='Modalidades de atención', choices=Modalidad.choices, widget=forms.CheckboxSelectMultiple,
    )


def productos_de(empresa):
    return ProductoEmpresa.objects.filter(empresa=empresa, activo=True).select_related('producto').order_by('producto__nombre')


class ProductoSucursalField(forms.ModelChoiceField):
    def label_from_instance(self, pe):
        return f'{pe.producto.nombre} · {pe.producto.codigo}'


class RecetaForm(forms.Form):
    producto = ProductoSucursalField(queryset=ProductoEmpresa.objects.none())
    porciones = forms.IntegerField(min_value=1, max_value=100_000, initial=1)
    rendimiento_bruto = forms.DecimalField(label='Rendimiento bruto', max_digits=14, decimal_places=6,
                                          min_value=Decimal('0.000001'), required=False)
    rendimiento_neto = forms.DecimalField(label='Rendimiento neto', max_digits=14, decimal_places=6,
                                         min_value=Decimal('0.000001'), required=False)
    minutos = forms.IntegerField(label='Minutos de preparación', min_value=0, max_value=10_080, initial=0)
    instrucciones = forms.CharField(max_length=10_000, required=False, widget=forms.Textarea(attrs={'rows': 4}))

    def __init__(self, *args, empresa, producto=None, **kwargs):
        super().__init__(*args, **kwargs)
        productos = productos_de(empresa)
        if producto is not None:
            productos = productos.filter(pk=producto.pk)
            self.fields['producto'].initial = producto
            self.fields['producto'].disabled = True
        self.fields['producto'].queryset = productos
        for campo in self.fields.values():
            campo.widget.attrs['class'] = 'form-select' if isinstance(campo.widget, forms.Select) else 'form-control'


class IngredienteForm(forms.Form):
    ingrediente = ProductoSucursalField(queryset=ProductoEmpresa.objects.none())
    cantidad = forms.DecimalField(min_value=Decimal('0.000001'), max_digits=14, decimal_places=6)
    unidad = forms.ChoiceField(choices=UnidadMedida.choices)
    merma = forms.DecimalField(label='Merma (%)', min_value=0, max_value=Decimal('99.99'),
                               max_digits=4, decimal_places=2, required=False)

    def __init__(self, *args, empresa, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['ingrediente'].queryset = productos_de(empresa)
        for campo in self.fields.values():
            campo.widget.attrs['class'] = 'form-select' if isinstance(campo.widget, forms.Select) else 'form-control'


IngredientesFormSet = formset_factory(IngredienteForm, extra=0, min_num=1, max_num=60,
                                     validate_min=True, validate_max=True, can_delete=True)


class InsumoForm(forms.Form):
    producto = ProductoSucursalField(queryset=ProductoEmpresa.objects.none())
    clasificacion = forms.ChoiceField(label='Clasificación', choices=Clasificacion.choices)
    densidad_g_ml = forms.DecimalField(label='Densidad en g/ml', min_value=Decimal('0.000001'),
                                      max_digits=12, decimal_places=6, required=False)

    def __init__(self, *args, empresa, producto=None, **kwargs):
        super().__init__(*args, **kwargs)
        productos = productos_de(empresa)
        if producto is not None:
            productos = productos.filter(pk=producto.pk)
            self.fields['producto'].initial = producto
            self.fields['producto'].disabled = True
        self.fields['producto'].queryset = productos


class ExistenciaSucursalField(forms.ModelChoiceField):
    def label_from_instance(self, existencia):
        return f'{existencia.producto.nombre} · {existencia.bodega.nombre} · {existencia.producto.unidad_medida}'


class LoteForm(forms.ModelForm):
    existencia = ExistenciaSucursalField(queryset=ExistenciaBodega.objects.none())

    class Meta:
        model = LoteGastronomico
        fields = ('existencia', 'codigo', 'cantidad', 'elaboracion', 'vencimiento')
        widgets = {campo: forms.DateInput(format='%Y-%m-%d', attrs={'type': 'date'})
                   for campo in ('elaboracion', 'vencimiento')}

    def __init__(self, *args, empresa, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['existencia'].queryset = existencias_de(empresa).order_by('producto__nombre', 'bodega__nombre')
        if self.instance.pk:
            self.fields['existencia'].disabled = True

    def clean_codigo(self):
        return self.cleaned_data['codigo'].upper()


class FefoForm(forms.Form):
    existencia = ExistenciaSucursalField(queryset=ExistenciaBodega.objects.none())
    cantidad = forms.DecimalField(max_digits=12, decimal_places=3, min_value=Decimal('0.001'))

    def __init__(self, *args, empresa, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['existencia'].queryset = existencias_de(empresa).order_by('producto__nombre', 'bodega__nombre')

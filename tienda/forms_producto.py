"""Alta de productos y disponibilidad comercial desde Tienda Online."""

from decimal import Decimal

from django import forms

from inventory.models import Category, Product


class ProductoTiendaForm(forms.ModelForm):
    precio_venta = forms.DecimalField(label='Precio de venta', min_value=Decimal('0.01'), max_digits=12, decimal_places=2)
    visible_en_tienda = forms.BooleanField(label='Visible en tienda online', required=False, initial=True)
    bajo_pedido = forms.BooleanField(label='Disponible bajo pedido', required=False)
    dias_entrega = forms.IntegerField(
        label='Días de entrega estimados', min_value=1, max_value=365, required=False,
        help_text='Días calendario contados desde la fecha del pedido.',
    )

    class Meta:
        model = Product
        fields = ('nombre', 'descripcion', 'codigo', 'categoria', 'unidad_medida', 'imagen')
        labels = {'codigo': 'SKU o código interno', 'imagen': 'Imagen principal'}
        widgets = {'descripcion': forms.Textarea(attrs={'rows': 4})}

    def __init__(self, *args, empresa, disponibilidad=None, **kwargs):
        self.empresa = empresa
        super().__init__(*args, **kwargs)
        self.fields['categoria'].queryset = Category.objects.filter(
            empresa=empresa,
        ).order_by('nombre')
        self.fields['categoria'].required = False
        self.fields['categoria'].help_text = 'Si no eliges categoría, se usará «Sin categoría».'
        for campo in self.fields.values():
            if isinstance(campo.widget, forms.CheckboxInput):
                clase = 'form-check-input'
            elif isinstance(campo.widget, forms.Select):
                clase = 'form-select'
            else:
                clase = 'form-control'
            campo.widget.attrs['class'] = clase
        if disponibilidad is not None:
            self.initial.update(
                precio_venta=disponibilidad.precio_venta, visible_en_tienda=disponibilidad.visible_en_tienda,
                bajo_pedido=disponibilidad.bajo_pedido, dias_entrega=disponibilidad.dias_entrega_bajo_pedido,
            )
            if self.instance.empresa_id != empresa.pk:
                for nombre in self.Meta.fields:
                    self.fields[nombre].disabled = True
                self.fields['categoria'].queryset = Category.objects.filter(pk=self.instance.categoria_id)

    def clean_codigo(self):
        codigo = self.cleaned_data['codigo'].strip().upper()
        if self.fields['codigo'].disabled:
            return self.instance.codigo
        if Product.objects.filter(
            empresa=self.empresa, codigo__iexact=codigo,
        ).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError('Ya hay un producto con este código en la empresa.')
        return codigo

    def clean(self):
        datos = super().clean()
        if datos.get('bajo_pedido') and not datos.get('dias_entrega') and 'dias_entrega' not in self.errors:
            self.add_error('dias_entrega', 'Indica cuántos días tarda la entrega de este producto.')
        return datos

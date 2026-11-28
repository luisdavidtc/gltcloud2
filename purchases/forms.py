"""
Formularios de la app purchases.

Mismo criterio que `sales.forms.SaleForm`: recibe la empresa actual y
filtra el selector de proveedor para que solo se puedan elegir
proveedores de esa empresa.
"""

import uuid

from django import forms

from company.models import Company, PaymentMethod
from inventory.forms import PrecioField
from inventory.models import Category, Product, UnidadMedida
from providers.models import Proveedor

from .models import Compra


class ProductoRapidoForm(forms.ModelForm):
    precio_venta = PrecioField(label='Precio de venta')
    inventariable = forms.TypedChoiceField(
        label='Producto inventariable', required=False, initial='True',
        choices=(('True', 'Producto inventariable'), ('False', 'Servicio — sin inventario')),
        coerce=lambda valor: valor == 'True', empty_value=True,
        widget=forms.Select(attrs={'class': 'form-select'}),
    )
    field_order = ('nombre', 'codigo', 'inventariable', 'unidad_medida', 'precio_venta', 'categoria')

    class Meta:
        model = Product
        fields = ('nombre', 'codigo', 'inventariable', 'unidad_medida', 'categoria')
        widgets = {
            'nombre': forms.TextInput(attrs={'class': 'form-control text-uppercase'}),
            'codigo': forms.TextInput(attrs={'class': 'form-control'}),
            'categoria': forms.Select(attrs={'class': 'form-select'}),
            'unidad_medida': forms.Select(attrs={'class': 'form-select'}),
        }

    def __init__(self, *args, empresa, **kwargs):
        super().__init__(*args, **kwargs)
        self.empresa = empresa
        self.fields['unidad_medida'].required = False
        codigo = self.fields['codigo']
        codigo.required = False
        codigo.help_text = 'Si lo dejas vacío, se genera un código de seis dígitos.'
        categoria = self.fields['categoria']
        categoria.required = False
        categoria.label = 'Categoría (opcional)'
        categoria.empty_label = 'Sin categoría'
        categoria.queryset = Category.objects.filter(empresa=empresa).order_by('nombre')

    def clean_unidad_medida(self):
        return self.cleaned_data['unidad_medida'] or UnidadMedida.UND

    def clean_nombre(self):
        return self.cleaned_data['nombre'].upper()

    def clean_codigo(self):
        codigo = self.cleaned_data['codigo'].upper()
        if codigo and Product.objects.filter(empresa=self.empresa, codigo__iexact=codigo).exists():
            raise forms.ValidationError('Ya existe un producto con este código.')
        return codigo


class CompraForm(forms.ModelForm):
    """Formulario de cabecera de la compra.

    Las líneas de detalle (ítems) se manejan aparte mediante JavaScript
    y se procesan manualmente en la vista — mismo patrón que
    `SaleForm`/`sale_create`.
    """

    adjunto = forms.FileField(required=False, label='Adjuntar documento',
                              widget=forms.ClearableFileInput(attrs={'class': 'form-control', 'accept': '.pdf,.jpg,.jpeg,.png,.webp'}))
    referencia_compra = forms.UUIDField(required=False, widget=forms.HiddenInput)

    def __init__(self, *args, empresa=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.empresa = empresa or getattr(self.instance, 'empresa', None)
        if not self.instance.pk and not self.is_bound:
            self.initial['fecha_documento'] = timezone.localdate()
            self.initial['referencia_compra'] = uuid.uuid4()
        self.fields['tipo_documento'].required = False
        if self.empresa:
            self.fields['proveedor'].queryset = Proveedor.objects.filter(
                empresa=self.empresa, estado=Proveedor.Estado.ACTIVO,
            )
            # Métodos con los que se puede pagar de contado: todos los
            # activos menos "Crédito" (eso es la forma de pago a crédito).
            company = Company.para_empresa(self.empresa)
            self.fields['metodo_pago'].queryset = (
                company.metodos_pago.filter(activo=True).exclude(codigo='credito').order_by('orden', 'nombre')
            )
        self.fields['metodo_pago'].required = False
        self.fields['metodo_pago'].empty_label = 'Efectivo (caja del día)'
        # Bodega donde entra la mercancía: solo las activas de ESTA empresa.
        from inventory.models import Bodega
        self.fields['bodega'].required = False
        self.fields['bodega'].empty_label = 'Bodega principal'
        self.fields['bodega'].queryset = (
            Bodega.objects.filter(empresa=self.empresa, activa=True) if self.empresa else Bodega.objects.none()
        )

    def clean(self):
        datos = super().clean()
        datos['tipo_documento'] = datos.get('tipo_documento') or 'factura'
        fecha, vence = datos.get('fecha_documento'), datos.get('vencimiento_documento')
        if fecha and fecha > timezone.localdate():
            self.add_error('fecha_documento', 'La fecha del documento no puede ser futura.')
        if vence and fecha and vence < fecha:
            self.add_error('vencimiento_documento', 'El vencimiento debe ser igual o posterior a la fecha del documento.')
        if datos.get('forma_pago') != Compra.FormaPago.CONTADO:
            datos['metodo_pago'] = None  # a crédito no se paga con ningún método
        return datos

    def clean_adjunto(self):
        archivo = self.cleaned_data['adjunto']
        if archivo is None:
            return None
        if archivo.size > 5 * 1024 * 1024:
            raise forms.ValidationError('El documento no puede superar 5 MB.')
        cabecera = archivo.read(12)
        archivo.seek(0)
        extension = archivo.name.rsplit('.', 1)[-1].lower()
        valido = {
            'pdf': cabecera.startswith(b'%PDF-'),
            'jpg': cabecera.startswith(b'\xff\xd8\xff'),
            'jpeg': cabecera.startswith(b'\xff\xd8\xff'),
            'png': cabecera.startswith(b'\x89PNG\r\n\x1a\n'),
            'webp': cabecera[:4] == b'RIFF' and cabecera[8:12] == b'WEBP',
        }
        if not valido.get(extension):
            raise forms.ValidationError('Adjunta un documento PDF, JPG, PNG o WEBP válido.')
        return archivo

    def clean_descuento_porcentaje(self):
        return _validar_porcentaje(self.cleaned_data['descuento_porcentaje'], 'El descuento')

    def clean_iva_porcentaje(self):
        return _validar_porcentaje(self.cleaned_data['iva_porcentaje'], 'El IVA')

    class Meta:
        model = Compra
        fields = (
            'proveedor', 'forma_pago', 'metodo_pago', 'bodega', 'numero_factura_proveedor',
            'descuento_porcentaje', 'iva_porcentaje', 'observaciones',
            'fecha_documento', 'vencimiento_documento', 'tipo_documento',
        )
        widgets = {
            'proveedor': forms.Select(attrs={'class': 'form-select d-none', 'id': 'id_proveedor'}),
            'forma_pago': forms.Select(attrs={'class': 'form-select', 'id': 'id_forma_pago'}),
            'metodo_pago': forms.Select(attrs={'class': 'form-select', 'id': 'id_metodo_pago'}),
            'bodega': forms.Select(attrs={'class': 'form-select', 'id': 'id_bodega'}),
            'numero_factura_proveedor': forms.TextInput(attrs={
                'class': 'form-control', 'id': 'id_numero_factura_proveedor',
                'placeholder': 'Número de factura',
            }),
            'descuento_porcentaje': forms.NumberInput(attrs={
                'class': 'form-control', 'step': '0.01', 'min': '0', 'max': '100',
                'id': 'id_descuento_porcentaje',
            }),
            'iva_porcentaje': forms.NumberInput(attrs={
                'class': 'form-control', 'step': '0.01', 'min': '0', 'max': '100',
                'id': 'id_iva_porcentaje',
            }),
            'observaciones': forms.Textarea(attrs={'class': 'form-control', 'rows': 2}),
            'tipo_documento': forms.Select(attrs={'class': 'form-select'}),
            'fecha_documento': forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}, format='%Y-%m-%d'),
            'vencimiento_documento': forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}, format='%Y-%m-%d'),
        }


# ===================== Órdenes de compra y recepciones =====================

from django.utils import timezone  # noqa: E402

from .models import OrdenCompra, RecepcionMercancia  # noqa: E402


def _validar_porcentaje(valor, etiqueta):
    if valor is not None and not (0 <= valor <= 100):
        raise forms.ValidationError(f'{etiqueta} debe estar entre 0 y 100.')
    return valor


class OrdenCompraForm(forms.ModelForm):
    """Cabecera de la orden. Las líneas llegan por JS (mismos ids que el
    formulario de Nueva compra, para reutilizar `purchase_form.js`)."""

    def __init__(self, *args, empresa=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.empresa = empresa or getattr(self.instance, 'empresa', None)
        if self.empresa:
            self.fields['proveedor'].queryset = Proveedor.objects.filter(
                empresa=self.empresa, estado=Proveedor.Estado.ACTIVO,
            )
        from inventory.models import Bodega
        self.fields['bodega'].required = False
        self.fields['bodega'].empty_label = 'Bodega principal'
        self.fields['bodega'].queryset = (
            Bodega.objects.filter(empresa=self.empresa, activa=True) if self.empresa else Bodega.objects.none()
        )
        self.fields['fecha_esperada'].required = False

    def clean_descuento_porcentaje(self):
        return _validar_porcentaje(self.cleaned_data.get('descuento_porcentaje'), 'El descuento')

    def clean_iva_porcentaje(self):
        return _validar_porcentaje(self.cleaned_data.get('iva_porcentaje'), 'El IVA')

    class Meta:
        model = OrdenCompra
        fields = (
            'proveedor', 'forma_pago', 'bodega', 'fecha_esperada',
            'descuento_porcentaje', 'iva_porcentaje', 'observaciones',
        )
        widgets = {
            'proveedor': forms.Select(attrs={'class': 'form-select d-none', 'id': 'id_proveedor'}),
            'forma_pago': forms.Select(attrs={'class': 'form-select', 'id': 'id_forma_pago'}),
            'bodega': forms.Select(attrs={'class': 'form-select', 'id': 'id_bodega'}),
            'fecha_esperada': forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}, format='%Y-%m-%d'),
            'descuento_porcentaje': forms.NumberInput(attrs={
                'class': 'form-control', 'step': '0.01', 'min': '0', 'max': '100', 'id': 'id_descuento_porcentaje',
            }),
            'iva_porcentaje': forms.NumberInput(attrs={
                'class': 'form-control', 'step': '0.01', 'min': '0', 'max': '100', 'id': 'id_iva_porcentaje',
            }),
            'observaciones': forms.Textarea(attrs={'class': 'form-control', 'rows': 2}),
        }


class RecepcionForm(forms.ModelForm):
    """Cabecera de la recepción: fecha, factura/remisión del proveedor y bodega."""

    def __init__(self, *args, empresa=None, **kwargs):
        super().__init__(*args, **kwargs)
        from inventory.models import Bodega
        self.fields['bodega'].required = False
        self.fields['bodega'].empty_label = 'Bodega de la orden / principal'
        self.fields['bodega'].queryset = (
            Bodega.objects.filter(empresa=empresa, activa=True) if empresa else Bodega.objects.none()
        )
        if not self.initial.get('fecha_recepcion') and not self.instance.pk:
            self.initial['fecha_recepcion'] = timezone.localdate()

    def clean_fecha_recepcion(self):
        fecha = self.cleaned_data['fecha_recepcion']
        if fecha > timezone.localdate():
            raise forms.ValidationError('La fecha de recepción no puede ser futura.')
        return fecha

    class Meta:
        model = RecepcionMercancia
        fields = ('fecha_recepcion', 'numero_factura_proveedor', 'bodega', 'observaciones')
        widgets = {
            'fecha_recepcion': forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}, format='%Y-%m-%d'),
            'numero_factura_proveedor': forms.TextInput(attrs={
                'class': 'form-control', 'placeholder': 'Factura o remisión del proveedor',
            }),
            'bodega': forms.Select(attrs={'class': 'form-select'}),
            'observaciones': forms.Textarea(attrs={'class': 'form-control', 'rows': 2}),
        }


class FacturaCompraForm(forms.Form):
    """Datos para generar la factura de compra desde una recepción."""

    forma_pago = forms.ChoiceField(
        label='Forma de pago', choices=Compra.FormaPago.choices, widget=forms.Select(attrs={'class': 'form-select', 'id': 'id_forma_pago'}),
    )
    metodo_pago = forms.ModelChoiceField(
        label='Pagar con', queryset=PaymentMethod.objects.none(), required=False,
        empty_label='Efectivo (caja del día)', widget=forms.Select(attrs={'class': 'form-select'}),
    )
    numero_factura_proveedor = forms.CharField(
        label='N.º factura del proveedor', max_length=50, required=False,
        widget=forms.TextInput(attrs={'class': 'form-control'}),
    )

    def __init__(self, *args, empresa=None, **kwargs):
        super().__init__(*args, **kwargs)
        if empresa:
            company = Company.para_empresa(empresa)
            self.fields['metodo_pago'].queryset = (
                company.metodos_pago.filter(activo=True).exclude(codigo='credito').order_by('orden', 'nombre')
            )

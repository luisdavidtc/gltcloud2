"""
Formularios de la app inventory.

Entrega 1 del plan multiempresa: `empresa` no se agregó a `fields` (la
interfaz no cambia, tal como pide la Fase 7/regla de "no modificar la
interfaz existente"), así que Django excluye automáticamente ese campo
de la validación `unique_together` por defecto. Por eso ambos formularios
reciben la empresa actual por fuera (`empresa=...` en el constructor,
la pasa la vista) y validan la unicidad de nombre/código a mano en
`clean_nombre`/`clean_codigo`, en vez de depender del comportamiento
automático de Django (que aquí no alcanza a cubrir el caso porque
`empresa` no es un campo visible del formulario).
"""

import re
from decimal import Decimal

from django import forms

from tenants.models import Alcance
from .cantidades import cantidad_decimal
from .models import Category, Product, UnidadMedida


class CategoryForm(forms.ModelForm):
    """Formulario para crear y editar categorías.

    Recibe `empresa` (la empresa actual, resuelta por la vista con
    `inventory.tenant_utils.obtener_empresa_actual`) para validar que el
    nombre no se repita *dentro de esa empresa* — antes del cambio a
    multiempresa, el nombre era único en todo el sistema; ahora dos
    empresas distintas sí pueden tener cada una una categoría "Accesorios".
    """

    def __init__(self, *args, empresa=None, **kwargs):
        super().__init__(*args, **kwargs)
        # Al editar, si no se pasó `empresa` explícitamente, se usa la que
        # ya tiene la instancia (nunca cambia de empresa desde el form).
        self.empresa = empresa or getattr(self.instance, 'empresa', None)

    class Meta:
        model = Category
        fields = ('nombre', 'descripcion')
        widgets = {
            'nombre': forms.TextInput(attrs={'class': 'form-control'}),
            'descripcion': forms.Textarea(attrs={'class': 'form-control', 'rows': 3}),
        }

    def clean_nombre(self):
        nombre = self.cleaned_data['nombre']
        if self.empresa:
            otros_nombres = Category.objects.filter(empresa=self.empresa).exclude(
                pk=self.instance.pk,
            ).values_list('nombre', flat=True)
            existe = any(otro.upper() == nombre.upper() for otro in otros_nombres.iterator())
            if existe:
                raise forms.ValidationError('Ya existe una categoría con este nombre.')
        return nombre.upper()


class PrecioInput(forms.TextInput):
    def __init__(self):
        super().__init__({'class': 'form-control', 'inputmode': 'decimal', 'data-precio': ''})

    def format_value(self, value):
        if isinstance(value, (int, Decimal)):
            entero, _, centavos = format(value, ',.2f').partition('.')
            centavos = centavos.rstrip('0')
            return '$ ' + entero.replace(',', '.') + (',' + centavos if centavos else '')
        return super().format_value(value)


class PrecioField(forms.DecimalField):
    def __init__(self, *, max_digits=12, **kwargs):
        super().__init__(min_value=0, max_digits=max_digits, decimal_places=2,
                         widget=PrecioInput, **kwargs)

    def to_python(self, value):
        if isinstance(value, str):
            value = value.strip()
            importe = value.removeprefix('$').strip()
            if re.fullmatch(r'-?(?:[0-9]{1,3}(?:\.[0-9]{3})+|[0-9]+)(?:,[0-9]{1,2})?', importe):
                value = importe.replace('.', '').replace(',', '.')
            elif not value.startswith('$') and re.fullmatch(r'-?[0-9]+\.[0-9]{1,2}', importe):
                value = importe
            elif value:
                raise forms.ValidationError(self.error_messages['invalid'], code='invalid')
        return super().to_python(value)


class ProductForm(forms.ModelForm):
    """Formulario para crear y editar productos.

    Recibe `empresa` igual que `CategoryForm`, para validar que el código
    no se repita *dentro de esa empresa* (antes era único en todo el
    sistema) y para que el selector de categoría solo ofrezca categorías
    de esa misma empresa.

    Fase N (ver tenants/PLAN_CATALOGO_MAESTRO_MULTIEMPRESA.md, sección
    2): `stock`/`stock_minimo`/`precio_compra`/`precio_venta` salen de
    `Meta.fields` — ya no son campos del maestro `Product`, son datos
    de `ProductoEmpresa` (uno por empresa). Se reemplazan por 4 campos
    "sueltos", no ligados al modelo, que la vista usa para actualizar
    el `ProductoEmpresa` de la empresa activa. Se agregan además
    `alcance` y `empresas_seleccionadas` — el widget de "compartir con
    otras empresas" — pero solo tienen efecto real si
    `accounts.decorators.puede_compartir_catalogo(request)` es True; la
    vista es quien valida esto en el backend (ver `inventory.views.
    product_create`/`product_update`), este formulario por sí solo NO
    es una barrera de seguridad, es solo la parte visual.
    """

    inventariable = forms.TypedChoiceField(
        label='Producto inventariable', required=False, coerce=lambda valor: valor == 'True',
        choices=(('True', 'Producto inventariable'), ('False', 'Servicio — sin inventario')),
        empty_value=None, widget=forms.Select(attrs={'class': 'form-select'}),
    )

    stock = forms.DecimalField(max_digits=12, decimal_places=3,
        label='Stock', min_value=0, initial=0,
        widget=forms.NumberInput(attrs={'class': 'form-control'}),
    )
    stock_minimo = forms.DecimalField(max_digits=12, decimal_places=3,
        label='Stock mínimo', min_value=0, initial=0,
        widget=forms.NumberInput(attrs={'class': 'form-control'}),
        help_text='Cuando el inventario llegue a este valor el sistema generará alertas.',
    )
    precio_compra = PrecioField(label='Precio de compra / costo', initial=0)
    precio_venta = PrecioField(
        label='Precio de venta', initial=0,
        help_text='Si el producto maneja IVA este valor debe incluirlo.',
    )
    precio_detal = PrecioField(label='Precio detal', required=False)
    precio_mayorista = PrecioField(label='Precio mayorista', required=False)
    precio_personalizado = PrecioField(label='Precio personalizado', required=False)
    visible_en_tienda = forms.BooleanField(
        label='Visible en tienda online', required=False,
        widget=forms.CheckboxInput(attrs={'class': 'form-check-input', 'role': 'switch'}),
        help_text=(
            'Publica el producto en el catálogo de la tienda online de esta empresa. '
            'Requiere precio de venta mayor a cero y existencias; no afecta al POS.'
        ),
    )
    alcance = forms.ChoiceField(
        label='Disponible para', choices=Alcance.choices, initial=Alcance.PROPIO, required=False,
        widget=forms.RadioSelect(attrs={'class': 'erp-radio-alcance'}),
        help_text='Solo un administrador de la Empresa Principal puede compartir con otras empresas.',
    )
    empresas_seleccionadas = forms.ModelMultipleChoiceField(
        label='Empresas', queryset=None, required=False,
        widget=forms.CheckboxSelectMultiple(attrs={'class': 'erp-checkbox-empresas'}),
    )

    def __init__(self, *args, empresa=None, empresas_disponibles=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.empresa = empresa or getattr(self.instance, 'empresa', None)
        for nombre, campo in self.fields.items():
            campo.required = nombre in ('nombre', 'codigo')
        if self.empresa:
            self.fields['categoria'].queryset = Category.objects.filter(empresa=self.empresa)

        # `empresas_disponibles` la pasa la vista: todas las empresas
        # del sistema excepto la activa (compartir catálogo es una
        # decisión de la Empresa Principal sobre todo el grupo, no se
        # limita a las empresas accesibles en sesión de quien comparte
        # — a diferencia del selector de empresa activa, que sí se
        # limita así; ver sección 9 del plan para el porqué de cada
        # caso).
        from tenants.models import Empresa
        from core.modulos import empresa_tiene_modulo
        if self.empresa and not empresa_tiene_modulo(self.empresa, 'mayorista'):
            self.fields.pop('precio_mayorista')
        self.fields['empresas_seleccionadas'].queryset = (
            empresas_disponibles if empresas_disponibles is not None else Empresa.objects.none()
        )

        if self.instance.pk:
            # Al editar: precarga stock/precio de la empresa activa y
            # las empresas con las que ya está compartido.
            if self.empresa:
                pe = self.instance.para_empresa(self.empresa)
                self.fields['stock'].initial = pe.stock
                self.fields['stock_minimo'].initial = pe.stock_minimo
                self.fields['precio_compra'].initial = pe.precio_compra
                self.fields['precio_venta'].initial = pe.precio_venta
                self.fields['precio_detal'].initial = pe.precio_detal
                if 'precio_mayorista' in self.fields:
                    self.fields['precio_mayorista'].initial = pe.precio_mayorista
                self.fields['precio_personalizado'].initial = pe.precio_personalizado
                self.fields['visible_en_tienda'].initial = pe.visible_en_tienda
            self.fields['alcance'].initial = self.instance.alcance
            self.fields['empresas_seleccionadas'].initial = self.instance.disponibilidad.exclude(
                empresa=self.empresa
            ).values_list('empresa_id', flat=True)

    class Meta:
        model = Product
        fields = (
            'nombre', 'categoria', 'inventariable', 'unidad_medida', 'codigo', 'codigo_barras', 'descripcion',
            'marca', 'modelo', 'imagen',
            'tipo_iva_compra', 'impuesto_compra_porcentaje',
            'aplica_impoconsumo_compra', 'impoconsumo_compra_porcentaje',
            'tipo_iva_venta', 'impuesto_venta_porcentaje',
        )
        widgets = {
            'nombre': forms.TextInput(attrs={'class': 'form-control', 'style': 'text-transform: uppercase'}),
            'categoria': forms.Select(attrs={'class': 'form-select'}),
            'unidad_medida': forms.Select(attrs={'class': 'form-select'}),
            'codigo': forms.TextInput(attrs={'class': 'form-control'}),
            'codigo_barras': forms.TextInput(attrs={'class': 'form-control'}),
            'descripcion': forms.Textarea(attrs={'class': 'form-control', 'rows': 3}),
            'marca': forms.TextInput(attrs={'class': 'form-control'}),
            'modelo': forms.TextInput(attrs={'class': 'form-control'}),
            'imagen': forms.ClearableFileInput(attrs={'class': 'form-control'}),
            'tipo_iva_compra': forms.Select(attrs={'class': 'form-select', 'id': 'id_tipo_iva_compra'}),
            'impuesto_compra_porcentaje': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01', 'id': 'id_impuesto_compra_porcentaje'}),
            'aplica_impoconsumo_compra': forms.Select(
                choices=((False, 'No'), (True, 'Sí')),
                attrs={'class': 'form-select', 'id': 'id_aplica_impoconsumo_compra'},
            ),
            'impoconsumo_compra_porcentaje': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01', 'id': 'id_impoconsumo_compra_porcentaje'}),
            'tipo_iva_venta': forms.Select(attrs={'class': 'form-select', 'id': 'id_tipo_iva_venta'}),
            'impuesto_venta_porcentaje': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01', 'id': 'id_impuesto_venta_porcentaje'}),
        }

    def clean(self):
        cleaned_data = super().clean()
        if self.instance.pk and cleaned_data.get('categoria') is None:
            cleaned_data['categoria'] = self.instance.categoria
        for field in (
            'stock', 'stock_minimo', 'precio_compra', 'precio_venta',
            'tipo_iva_compra', 'impuesto_compra_porcentaje', 'impoconsumo_compra_porcentaje',
            'tipo_iva_venta', 'impuesto_venta_porcentaje',
        ):
            if field in cleaned_data and cleaned_data[field] in (None, ''):
                cleaned_data[field] = self[field].initial
        if cleaned_data.get('inventariable') is None:
            cleaned_data['inventariable'] = self.instance.inventariable
        if not cleaned_data['inventariable']:
            if cleaned_data.get('stock'):
                self.add_error('stock', 'Un servicio no puede tener existencias.')
            if self.instance.pk and self.instance.inventariable:
                from sales.models import Sale, SaleItem

                if self.instance.disponibilidad.exclude(stock=0).exists():
                    self.add_error('inventariable', 'Vacía las existencias de todas las sucursales antes de cambiarlo a servicio.')
                elif SaleItem.objects.filter(producto=self.instance, movio_inventario=True).exclude(
                    venta__estado=Sale.Estado.ANULADA,
                ).exists():
                    self.add_error('inventariable', 'Este producto tiene ventas que aún podrían devolver unidades al inventario.')
            cleaned_data['stock_minimo'] = 0
        unidad = cleaned_data.get('unidad_medida') or self.instance.unidad_medida
        cleaned_data['unidad_medida'] = unidad
        for campo in ('stock', 'stock_minimo'):
            if campo in cleaned_data:
                try:
                    cantidad_decimal(cleaned_data[campo], unidad)
                except ValueError as exc:
                    self.add_error(campo, str(exc))
        if self.instance.pk and self.instance.unidad_medida != unidad:
            if self.instance.unidad_medida != UnidadMedida.UND or unidad == UnidadMedida.UND:
                from .models import MovimientoInventario

                if (self.instance.disponibilidad.filter(stock__gt=0).exists()
                        or MovimientoInventario.objects.filter(producto=self.instance).exists()):
                    self.add_error('unidad_medida', 'Este producto ya tiene existencias o movimientos en su unidad actual.')

        if self.instance._state.adding:
            for field in ('codigo_barras', 'descripcion', 'marca', 'modelo'):
                value = cleaned_data.get(field)
                if isinstance(value, str):
                    cleaned_data[field] = value.upper()
        if self.empresa and 'codigo' in cleaned_data:
            from .variantes import leer_variantes

            try:
                cleaned_data['variantes'] = leer_variantes(
                    self.data.get('variantes_json'), self.empresa, self.instance,
                    cleaned_data['codigo'], cleaned_data.get('codigo_barras', ''),
                    cleaned_data['inventariable'], unidad,
                )
            except forms.ValidationError as exc:
                self.add_error(None, exc)
        return cleaned_data

    def clean_nombre(self):
        return self.cleaned_data['nombre'].upper()

    def clean_codigo(self):
        codigo = self.cleaned_data['codigo']
        if self.instance._state.adding:
            codigo = codigo.upper()
        if self.empresa:
            existe = (
                Product.objects.filter(empresa=self.empresa, codigo__iexact=codigo)
                .exclude(pk=self.instance.pk)
                .exists()
            )
            if existe:
                raise forms.ValidationError('Ya existe un producto con este código.')
        return codigo

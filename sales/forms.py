"""
Formularios de la app sales.

Auditoría de arquitectura multiempresa: `SaleForm` ahora recibe la
empresa actual (`empresa=...`, la pasa la vista) y filtra el selector
de `cliente` para que solo se puedan elegir clientes de esa empresa —
antes usaba el queryset por defecto de Django (`Client.objects.all()`),
que mostraba clientes de todas las empresas.
"""

from django import forms

from clients.models import Client

from .models import ResponsablePOS, Sale


class SaleForm(forms.ModelForm):
    """Formulario de cabecera de la venta.

    Las líneas de detalle (ítems) se manejan aparte mediante JavaScript y
    se procesan manualmente en la vista.
    """

    def __init__(self, *args, empresa=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.empresa = empresa or getattr(self.instance, 'empresa', None)
        self.fields['responsable'].queryset = ResponsablePOS.objects.none()
        self.fields['responsable'].empty_label = 'Responsable sin asignar'
        if self.empresa:
            self.fields['cliente'].queryset = Client.objects.filter(empresa=self.empresa)
            self.fields['responsable'].queryset = ResponsablePOS.objects.filter(
                empresa=self.empresa, activo=True,
            )

    class Meta:
        model = Sale
        # `iva_porcentaje` ya NO es un campo editable del formulario: en
        # Colombia el precio de venta ya incluye el IVA, así que el %
        # ahora es un dato derivado que `Sale.recalcular()` calcula solo
        # (promedio ponderado de lo que trae cada `SaleItem.iva_porcentaje`,
        # tomado del producto). Ver sales/models.py.
        # `metodo_pago` quedó fuera del formulario: desde que una venta
        # puede pagarse con 1 a 3 métodos (`SalePayment`, ver
        # sales/models.py), este campo ya no se llena a mano ni se
        # valida acá -sales.views.sale_create lo calcula y lo guarda
        # él mismo ('efectivo'/'tarjeta_debito'/etc. si hay una sola
        # línea de pago, 'mixto' si hay 2 o más) después de crear los
        # `SalePayment` a partir de lo que llega del modal "Confirmar
        # Venta"-. El campo del modelo conserva su default ('efectivo')
        # únicamente como valor transitorio entre el `venta.save()`
        # inicial y ese ajuste, dentro de la misma transacción.
        fields = (
            'cliente', 'responsable', 'descuento_porcentaje',
            'observaciones',
        )
        widgets = {
            'cliente': forms.Select(attrs={'class': 'form-select', 'id': 'id_cliente'}),
            'responsable': forms.Select(attrs={'class': 'btn pos-document-toggle', 'title': 'Responsable comercial'}),
            'descuento_porcentaje': forms.NumberInput(attrs={
                'class': 'form-control', 'step': '0.01', 'min': '0', 'max': '100',
                'id': 'id_descuento_porcentaje',
            }),
            'observaciones': forms.Textarea(attrs={'class': 'form-control', 'rows': 2}),
        }

from django import forms
from django.contrib import messages
from django.db import transaction
from django.db.models import Count, DecimalField, ExpressionWrapper, F, Q, Sum
from django.shortcuts import redirect, render
from django.views.decorators.http import require_http_methods

from accounts.decorators import admin_required
from company.models import Company
from .consecutivos import MAXIMO_CONSECUTIVO, SERIES, bloquear_empresa, siguiente_numero
from .models import ConfiguracionInventario, ProductoEmpresa
from .tenant_utils import obtener_empresa_actual


class ConsecutivosForm(forms.Form):
    ajuste = forms.IntegerField(label='Siguiente ajuste (AJ)', max_value=MAXIMO_CONSECUTIVO)
    traslado = forms.IntegerField(label='Siguiente traslado entre bodegas (TB)', max_value=MAXIMO_CONSECUTIVO)

    def __init__(self, *args, siguientes, **kwargs):
        super().__init__(*args, **kwargs)
        for serie, field in self.fields.items():
            minimo = siguientes[serie]
            field.widget.attrs['class'] = 'form-control'
            if minimo > MAXIMO_CONSECUTIVO:
                field.disabled = True
                field.required = False
                field.help_text = 'Serie agotada.'
                continue
            self.initial[serie] = minimo
            field.widget.attrs['min'] = minimo
            field.help_text = f'Mínimo disponible: {minimo}'

    def clean(self):
        data = super().clean()
        for serie, minimo in self.initial.items():
            if serie in data and data[serie] < minimo:
                self.add_error(serie, 'El consecutivo no puede retroceder.')
        return data


def _resumen(empresa):
    return ProductoEmpresa.objects.filter(empresa=empresa).aggregate(
        valor=Sum(ExpressionWrapper(
            F('stock') * F('costo_promedio'), output_field=DecimalField(max_digits=30, decimal_places=2),
        ), default=0),
        unidades=Sum('stock', default=0),
        productos=Count('pk', filter=Q(activo=True)),
        stock_bajo=Count('pk', filter=Q(activo=True, stock__lte=F('stock_minimo'))),
        sin_costo=Count('pk', filter=Q(stock__gt=0, costo_promedio=0)),
    )


@admin_required
@require_http_methods(['GET', 'POST'])
def configuracion(request):
    empresa = obtener_empresa_actual(request)
    if request.method == 'POST':
        with transaction.atomic():
            bloquear_empresa(empresa)
            siguientes = {serie: siguiente_numero(empresa, serie) for serie in SERIES}
            form = ConsecutivosForm(request.POST, siguientes=siguientes)
            if form.is_valid():
                cambios = {
                    campo: form.cleaned_data[serie]
                    for serie, (_, campo) in SERIES.items() if form.cleaned_data[serie] is not None
                }
                if cambios:
                    ConfiguracionInventario.objects.update_or_create(empresa=empresa, defaults=cambios)
                messages.success(request, 'Consecutivos de inventario guardados.')
                return redirect('inventory:configuracion')
    else:
        siguientes = {serie: siguiente_numero(empresa, serie) for serie in SERIES}
        form = ConsecutivosForm(siguientes=siguientes)

    moneda = Company.objects.filter(empresa=empresa).values_list('moneda', flat=True).first()
    return render(request, 'inventory/configuracion.html', {
        'form': form, 'seccion_activa': 'configuracion_empresa', 'empresa': empresa,
        'resumen': _resumen(empresa), 'moneda': moneda or Company.Moneda.COP,
    })

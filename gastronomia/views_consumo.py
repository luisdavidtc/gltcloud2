from decimal import ROUND_FLOOR, Decimal
from urllib.parse import urlencode

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import Sum
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_http_methods, require_safe

from core.modulos import empresa_tiene_modulo, requiere_modulo
from inventory.bodegas import principal_de_existente
from inventory.kardex import construir
from inventory.models import Bodega, ExistenciaBodega, MovimientoInventario, ProductoEmpresa
from inventory.views_kardex import _sucursales_consultables
from platform_admin.models import RegistroAuditoria
from security.privilegios import tiene_permiso

from .consumo_venta import resolver_receta, stock_bodega
from .models import ConfiguracionConsumo, DescuentoPorReceta, PoliticaStockReceta, VersionReceta
from .views import empresa_autorizada


class ConfigurarConsumoForm(forms.Form):
    modo = forms.ChoiceField(choices=(('directo', 'Producto directo'), ('receta', 'Por receta')))
    politica = forms.ChoiceField(label='Política de faltantes del local', choices=PoliticaStockReceta.choices)
    bodega = forms.ModelChoiceField(queryset=Bodega.objects.none(), required=False, empty_label='Bodega principal')


def validar_intervalo(form, datos):
    if datos.get('desde') and datos.get('hasta') and datos['desde'] > datos['hasta']:
        form.add_error('hasta', 'La fecha final debe ser posterior o igual a la inicial.')
    return datos


class SimularConsumoForm(forms.Form):
    cantidad = forms.DecimalField(label='Platos', max_digits=9, decimal_places=3, min_value=Decimal('0.001'), initial=1, required=False)
    bodega = forms.ModelChoiceField(queryset=Bodega.objects.none(), required=False, empty_label='Bodega configurada')
    ingrediente = forms.ModelChoiceField(queryset=ProductoEmpresa.objects.none(), required=False, empty_label='Primer ingrediente')
    desde = forms.DateField(required=False, widget=forms.DateInput(attrs={'type': 'date'}))
    hasta = forms.DateField(required=False, widget=forms.DateInput(attrs={'type': 'date'}))

    def clean(self):
        return validar_intervalo(self, super().clean())


class FiltrosConsumoForm(forms.Form):
    bodega = forms.ModelChoiceField(
        queryset=Bodega.objects.none(), required=False, empty_label='Todas las bodegas',
        widget=forms.Select(attrs={'class': 'form-select'}),
    )
    desde = forms.DateField(required=False, widget=forms.DateInput(format='%Y-%m-%d', attrs={
        'type': 'date', 'class': 'form-control',
    }))
    hasta = forms.DateField(required=False, widget=forms.DateInput(format='%Y-%m-%d', attrs={
        'type': 'date', 'class': 'form-control',
    }))

    def clean(self):
        return validar_intervalo(self, super().clean())


@login_required
@requiere_modulo('gastronomia')
@require_http_methods(['GET', 'POST'])
def ficha_consumo(request, pk):
    empresa = empresa_autorizada(request, 'gastronomia.recetas')
    producto = get_object_or_404(ProductoEmpresa.objects.select_related('producto', 'empresa'), pk=pk, empresa=empresa)
    vigente = VersionReceta.objects.filter(producto_empresa=producto).first()
    config = ConfiguracionConsumo.objects.filter(empresa=empresa).select_related('bodega').first()
    modo_receta = DescuentoPorReceta.objects.filter(producto_empresa=producto).exists()
    puede_editar = tiene_permiso(request, 'gastronomia.configurar')
    bodegas = Bodega.objects.filter(empresa=empresa, activa=True)
    ajustes = ConfigurarConsumoForm(request.POST if request.method == 'POST' else None, initial={
        'modo': 'receta' if modo_receta else 'directo',
        'politica': config.politica if config else PoliticaStockReceta.ALERTA,
        'bodega': config.bodega_id if config else None,
    })
    ajustes.fields['bodega'].queryset = bodegas
    if request.method == 'POST':
        empresa_autorizada(request, 'gastronomia.configurar')
        if ajustes.is_valid():
            datos = ajustes.cleaned_data
            if datos['modo'] == 'receta' and (vigente is None or not producto.activo):
                ajustes.add_error('modo', 'Publica una receta vigente para este producto activo antes de habilitar el consumo.')
            else:
                with transaction.atomic():
                    type(empresa).objects.select_for_update().get(pk=empresa.pk)
                    ConfiguracionConsumo.objects.update_or_create(empresa=empresa, defaults={
                        'politica': datos['politica'], 'bodega': datos['bodega'],
                    })
                    if datos['modo'] == 'receta':
                        DescuentoPorReceta.objects.get_or_create(producto_empresa=producto)
                    else:
                        DescuentoPorReceta.objects.filter(producto_empresa=producto).delete()
                    RegistroAuditoria.objects.create(
                        empresa=empresa, usuario=request.user, modelo='inventory.ProductoEmpresa',
                        objeto_id=str(pk), accion='Configuró el consumo gastronómico',
                        valor_anterior={'modo': 'receta' if modo_receta else 'directo'},
                        valor_nuevo={'modo': datos['modo'], 'politica': datos['politica'],
                                     'bodega': datos['bodega'].pk if datos['bodega'] else None},
                    )
                messages.success(request, 'Configuración de consumo guardada.')
                return redirect('gastronomia:ficha_consumo', pk=pk)

    consulta = SimularConsumoForm(request.GET or None)
    consulta.fields['bodega'].queryset = bodegas
    consulta.fields['ingrediente'].queryset = ProductoEmpresa.objects.filter(empresa=empresa).select_related('producto')
    datos = consulta.cleaned_data if consulta.is_valid() else {}
    cantidad = datos.get('cantidad') or Decimal(1)
    principal = principal_de_existente(empresa)
    bodega = datos.get('bodega') or (config.bodega if config else None) or principal
    simulacion, error = [], ''
    if vigente:
        try:
            _, _, requisitos = resolver_receta(producto, cantidad)
        except ValueError as exc:
            error = str(exc)
        else:
            for insumo in consulta.fields['ingrediente'].queryset.filter(pk__in=requisitos).order_by('producto__nombre'):
                hay = stock_bodega(insumo, bodega, principal)
                requiere = requisitos[insumo.pk]
                simulacion.append({
                    'pe': insumo, 'hay': hay, 'requiere': requiere, 'falta': max(0, requiere - hay),
                    'bajo': hay - requiere < insumo.stock_minimo,
                    'platos': (max(0, hay) * cantidad / requiere).to_integral_value(rounding=ROUND_FLOOR),
                })
    ingrediente = datos.get('ingrediente') or (simulacion[0]['pe'] if simulacion else None)
    tabla = None
    stock_ingrediente = None
    parametros = {'sucursal': empresa.pk}
    if ingrediente:
        filtros = {'desde': datos.get('desde'), 'hasta': datos.get('hasta'), 'bodega': bodega}
        tabla = construir(empresa, ingrediente.producto, **filtros)
        stock_ingrediente = stock_bodega(ingrediente, bodega, principal)
        parametros.update(producto=ingrediente.producto_id)
        parametros.update({k: v.pk if k == 'bodega' else v.isoformat() for k, v in filtros.items() if v})
    return render(request, 'gastronomia/consumo_producto.html', {
        'producto': producto, 'vigente': vigente, 'modo_receta': modo_receta, 'puede_editar': puede_editar,
        'ajustes': ajustes, 'consulta': consulta, 'simulacion': simulacion, 'error': error,
        'maximo': min((fila['platos'] for fila in simulacion), default=None),
        'ingrediente': ingrediente, 'tabla': tabla, 'query': urlencode(parametros),
        'stock_ingrediente': stock_ingrediente,
        'bodega': bodega, 'seccion_activa': 'gastronomia',
    })


@login_required
@requiere_modulo('gastronomia')
@require_safe
def consumo_teorico(request):
    empresa = empresa_autorizada(request, 'gastronomia.recetas')
    locales = [local for local in _sucursales_consultables(request)
               if local.pk == empresa.pk or (request.user.rol_en(local) in ('admin', 'gerente', 'inventario')
                                            and empresa_tiene_modulo(local, 'gastronomia'))]
    local = next((local for local in locales if str(local.pk) == request.GET.get('sucursal')), empresa)
    bodegas = Bodega.objects.filter(empresa=local).order_by('nombre')
    consulta = FiltrosConsumoForm(request.GET)
    consulta.fields['bodega'].queryset = bodegas
    filtros_validos = consulta.is_valid()
    datos = consulta.cleaned_data if filtros_validos else {}
    origen = MovimientoInventario.Origen
    consumo = MovimientoInventario.objects.filter(empresa=local, origen__in=(origen.CONSUMO_RECETA, origen.REVERSA_RECETA))
    if datos.get('desde'):
        consumo = consumo.filter(fecha__date__gte=datos['desde'])
    if datos.get('hasta'):
        consumo = consumo.filter(fecha__date__lte=datos['hasta'])
    if datos.get('bodega'):
        consumo = consumo.filter(bodega=datos['bodega'])
    filas = consumo.values('producto__nombre', 'producto__unidad_medida', 'bodega__nombre', 'origen').annotate(
        unidades=Sum('cantidad'),
    ).order_by('producto__nombre', 'bodega__nombre', 'origen')
    negativos = ExistenciaBodega.objects.filter(empresa=local, stock__lt=0).select_related('bodega', 'producto')
    if datos.get('bodega'):
        negativos = negativos.filter(bodega=datos['bodega'])
    if not filtros_validos:
        filas, negativos = filas.none(), negativos.none()
    if filtros_validos and request.GET.get('exportar') == 'xlsx':
        from openpyxl import Workbook

        libro = Workbook()
        hoja = libro.active
        hoja.title = 'Consumo teórico'
        hoja.append(['Insumo', 'Unidad', 'Bodega', 'Tipo', 'Cantidad'])
        for fila in filas:
            hoja.append([fila['producto__nombre'], fila['producto__unidad_medida'], fila['bodega__nombre'],
                         origen(fila['origen']).label, fila['unidades']])
            for celda in hoja[hoja.max_row][:4]:
                if celda.value is not None:
                    celda.data_type = 's'
        salida = HttpResponse(content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
        salida['Content-Disposition'] = 'attachment; filename="consumo-teorico.xlsx"'
        libro.save(salida)
        return salida
    return render(request, 'gastronomia/consumo_teorico.html', {
        'filas': filas, 'negativos': negativos, 'locales': locales, 'local': local, 'consulta': consulta,
        'seccion_activa': 'gastronomia', 'filtros_validos': filtros_validos,
        'exportacion': urlencode({
            'sucursal': local.pk, 'exportar': 'xlsx',
            **{campo: valor.pk if campo == 'bodega' else valor for campo, valor in datos.items() if valor},
        }) if filtros_validos else '',
    })

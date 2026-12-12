from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_http_methods, require_safe

from core.modulos import requiere_modulo
from platform_admin.models import RegistroAuditoria
from security.privilegios import tiene_permiso
from tenants.models import Empresa

from .forms import ConfiguracionForm, IngredientesFormSet, InsumoForm, RecetaForm, productos_de
from .models import ConfiguracionGastronomica, FichaInsumo, VersionReceta
from .recetas import publicar_receta, ultimas_versiones


def empresa_autorizada(request, privilegio):
    empresa = getattr(request, 'empresa', None)
    if empresa is None or not tiene_permiso(request, privilegio):
        raise PermissionDenied
    return empresa


@login_required
@requiere_modulo('gastronomia')
@require_safe
def panel(request):
    empresa = empresa_autorizada(request, 'gastronomia.panel')
    config = ConfiguracionGastronomica.objects.filter(empresa=empresa).first()
    return render(request, 'gastronomia/panel.html', {'config': config, 'seccion_activa': 'gastronomia'})


@login_required
@requiere_modulo('gastronomia')
@require_http_methods(['GET', 'POST'])
def configuracion(request):
    empresa = empresa_autorizada(request, 'gastronomia.configurar')
    config = ConfiguracionGastronomica.objects.filter(empresa=empresa).first()
    form = ConfiguracionForm(
        request.POST if request.method == 'POST' else None,
        initial={'modalidades': config.modalidades if config else []},
    )
    if request.method == 'POST' and form.is_valid():
        with transaction.atomic():
            Empresa.objects.select_for_update().get(pk=empresa.pk)
            config = ConfiguracionGastronomica.objects.filter(empresa=empresa).first()
            anteriores = config.modalidades if config else []
            nuevas = form.cleaned_data['modalidades']
            if set(anteriores) != set(nuevas):
                config, _ = ConfiguracionGastronomica.objects.update_or_create(
                    empresa=empresa, defaults={'modalidades': nuevas},
                )
                RegistroAuditoria.objects.create(
                    empresa=empresa, usuario=request.user, accion='Configuró las modalidades de Gastronomía',
                    modelo='gastronomia.ConfiguracionGastronomica', objeto_id=str(config.pk),
                    valor_anterior={'modalidades': anteriores}, valor_nuevo={'modalidades': nuevas},
                )
        messages.success(request, 'Modalidades guardadas.')
        return redirect('gastronomia:panel')
    return render(request, 'gastronomia/configuracion.html', {'form': form, 'seccion_activa': 'gastronomia'})


@login_required
@requiere_modulo('gastronomia')
@require_safe
def recetas(request):
    empresa = empresa_autorizada(request, 'gastronomia.recetas')
    versiones = ultimas_versiones(empresa).select_related('producto_empresa__producto').order_by('producto_empresa__producto__nombre')
    insumos = FichaInsumo.objects.filter(producto_empresa__empresa=empresa).select_related('producto_empresa__producto')
    return render(request, 'gastronomia/recetas.html', {
        'versiones': versiones, 'insumos': insumos, 'seccion_activa': 'gastronomia',
    })


@login_required
@requiere_modulo('gastronomia')
@require_safe
def receta_detalle(request, pk):
    empresa = empresa_autorizada(request, 'gastronomia.recetas')
    version = get_object_or_404(
        VersionReceta.objects.select_related('producto_empresa__producto'),
        pk=pk, producto_empresa__empresa=empresa,
    )
    historial = VersionReceta.objects.filter(producto_empresa=version.producto_empresa).defer('ingredientes')
    return render(request, 'gastronomia/receta_detalle.html', {
        'version': version, 'historial': historial, 'seccion_activa': 'gastronomia',
    })


@login_required
@requiere_modulo('gastronomia')
@require_http_methods(['GET', 'POST'])
def receta_form(request, producto_id=None):
    empresa = empresa_autorizada(request, 'gastronomia.recetas')
    producto = get_object_or_404(productos_de(empresa), pk=producto_id) if producto_id else None
    anterior = VersionReceta.objects.filter(producto_empresa=producto).first() if producto else None
    inicial = {
        'porciones': anterior.porciones, 'minutos': anterior.minutos, 'instrucciones': anterior.instrucciones,
    } if anterior else None
    lineas = [{
        'ingrediente': l['producto_empresa_id'], 'cantidad': l['cantidad'], 'unidad': l['unidad'],
    } for l in anterior.ingredientes] if anterior else None
    datos = request.POST if request.method == 'POST' else None
    form = RecetaForm(datos, empresa=empresa, producto=producto, initial=inicial)
    ingredientes = IngredientesFormSet(datos, initial=lineas, form_kwargs={'empresa': empresa})
    if request.method == 'POST' and form.is_valid() and ingredientes.is_valid():
        campos = form.cleaned_data
        try:
            version = publicar_receta(
                empresa, request.user, campos['producto'].pk,
                [f.cleaned_data for f in ingredientes if f.cleaned_data and not f.cleaned_data['DELETE']],
                porciones=campos['porciones'], minutos=campos['minutos'], instrucciones=campos['instrucciones'],
            )
        except ValidationError as error:
            form.add_error(None, error)
        else:
            messages.success(request, 'Versión de receta guardada.')
            return redirect('gastronomia:receta_detalle', pk=version.pk)
    return render(request, 'gastronomia/receta_form.html', {
        'form': form, 'ingredientes': ingredientes, 'seccion_activa': 'gastronomia',
    })


@login_required
@requiere_modulo('gastronomia')
@require_http_methods(['GET', 'POST'])
def insumo(request, producto_id=None):
    empresa = empresa_autorizada(request, 'gastronomia.recetas')
    producto = get_object_or_404(productos_de(empresa), pk=producto_id) if producto_id else None
    ficha = FichaInsumo.objects.filter(producto_empresa=producto).first() if producto else None
    inicial = {'clasificacion': ficha.clasificacion, 'densidad_g_ml': ficha.densidad_g_ml} if ficha else None
    form = InsumoForm(request.POST if request.method == 'POST' else None,
                      empresa=empresa, producto=producto, initial=inicial)
    if request.method == 'POST' and form.is_valid():
        datos = form.cleaned_data
        with transaction.atomic():
            Empresa.objects.select_for_update().get(pk=empresa.pk)
            ficha, _ = FichaInsumo.objects.update_or_create(
                producto_empresa=datos['producto'],
                defaults={'clasificacion': datos['clasificacion'], 'densidad_g_ml': datos['densidad_g_ml']},
            )
            RegistroAuditoria.objects.create(
                empresa=empresa, usuario=request.user, accion='Guardó la ficha gastronómica de un insumo',
                modelo='gastronomia.FichaInsumo', objeto_id=str(ficha.pk),
                valor_nuevo={'clasificacion': ficha.clasificacion, 'densidad': str(ficha.densidad_g_ml)},
            )
        messages.success(request, 'Ficha de insumo guardada.')
        return redirect('gastronomia:recetas')
    return render(request, 'gastronomia/configuracion.html', {
        'form': form, 'insumo': True, 'seccion_activa': 'gastronomia',
    })

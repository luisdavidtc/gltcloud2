from datetime import timedelta

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import F, Q
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.template.loader import render_to_string
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_safe

from core.modulos import requiere_modulo
from platform_admin.models import RegistroAuditoria
from security.privilegios import tiene_permiso
from tenants.models import Empresa

from .forms import ConfiguracionForm, FefoForm, IngredientesFormSet, InsumoForm, LoteForm, RecetaForm, productos_de
from .lotes import estado_existencias, existencias_de, guardar_lote, proponer_fefo
from .models import ConfiguracionGastronomica, FichaInsumo, LoteGastronomico, VersionReceta
from .recetas import publicar_receta


def empresa_autorizada(request, privilegio):
    empresa = getattr(request, 'empresa', None)
    if empresa is None or not tiene_permiso(request, privilegio):
        raise PermissionDenied
    return empresa


@login_required
@requiere_modulo('gastronomia')
@never_cache
@require_safe
def panel(request):
    from .panel import navegacion, resumen

    empresa = empresa_autorizada(request, 'gastronomia.panel')
    nav = navegacion(request, empresa)
    contexto = {'nav': nav, **resumen(request, empresa, nav), 'seccion_activa': 'gastronomia'}
    if request.GET.get('en_vivo') == '1':
        return HttpResponse(render_to_string('gastronomia/panel_en_vivo.html', contexto))
    return render(request, 'gastronomia/panel.html', contexto)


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
    grupos = (
        ('Atención en el local', {
            'mesa': 'Atiende pedidos desde el salón.',
            'cafeteria': 'Combina el POS con el salón si está habilitado.',
            'bar': 'Accede al salón y a las comandas por estación.',
        }),
        ('Venta directa', {
            'mostrador': 'Abre el POS desde Gastronomía.',
            'panaderia': 'Cobra productos directamente en el POS.',
            'rapidas': 'Accede al POS para cobrar en caja.',
            'autoservicio': 'Registra y cobra las compras en el POS.',
            'ambulante': 'Usa el POS sin salón si es la única modalidad activa.',
        }),
        ('Pedidos fuera del local', {
            'llevar': 'Identifica el servicio para recoger.',
            'domicilio': 'Identifica el servicio a domicilio.',
        }),
    )
    opciones = {opcion.data['value']: opcion for opcion in form['modalidades']}
    return render(request, 'gastronomia/configuracion.html', {
        'form': form, 'seccion_activa': 'gastronomia',
        'grupos': [(titulo, [(opciones[codigo], ayuda) for codigo, ayuda in grupo.items()])
                   for titulo, grupo in grupos],
    })


@login_required
@requiere_modulo('gastronomia')
@require_safe
def recetas(request):
    empresa = empresa_autorizada(request, 'gastronomia.recetas')
    from .fichas_panel import contexto_fichas

    contexto = contexto_fichas(empresa, request.GET)
    if request.GET.get('exportar') == 'csv':
        import csv

        from django.http import HttpResponse

        salida = HttpResponse('﻿', content_type='text/csv; charset=utf-8')
        salida['Content-Disposition'] = 'attachment; filename="recetas-vigentes.csv"'
        escritor = csv.writer(salida)
        escritor.writerow(('Producto', 'Categoría', 'Versión', 'Porciones', 'Costo por porción',
                           'Precio de venta', 'Margen (%)', 'Stock estimado'))
        for fila in contexto['filas']:
            version = fila['version']
            nombre = fila['pe'].producto.nombre
            categoria = fila['categoria'].nombre
            if nombre.lstrip().startswith(('=', '+', '-', '@')):
                nombre = "'" + nombre
            if categoria.lstrip().startswith(('=', '+', '-', '@')):
                categoria = "'" + categoria
            escritor.writerow((nombre, categoria, version.numero, version.porciones, version.costo_porcion,
                               fila['pe'].precio_venta, fila['margen'], fila['stock']))
        return salida
    return render(request, 'gastronomia/recetas.html', contexto)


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
        'rendimiento_bruto': anterior.rendimiento_bruto, 'rendimiento_neto': anterior.rendimiento_neto,
    } if anterior else None
    lineas = [{
        'ingrediente': l['producto_empresa_id'], 'cantidad': l['cantidad'], 'unidad': l['unidad'], 'merma': l.get('merma'),
    } for l in anterior.ingredientes] if anterior else None
    datos = request.POST if request.method == 'POST' else None
    form = RecetaForm(datos, empresa=empresa, producto=producto, initial=inicial)
    ingredientes = IngredientesFormSet(datos, initial=lineas, form_kwargs={'empresa': empresa})
    from .resumen_receta import catalogo_receta, cotizar_receta

    if request.method == 'POST' and request.GET.get('resumen') == '1':
        margen = forms.DecimalField(min_value=0, max_value=95, max_digits=4, decimal_places=2)
        if not (form.is_valid() and ingredientes.is_valid()):
            return JsonResponse({'error': 'Completa el producto, las porciones y los ingredientes válidos.'}, status=400)
        vigentes = [(i, fila.cleaned_data) for i, fila in enumerate(ingredientes)
                    if fila.cleaned_data and not fila.cleaned_data['DELETE']]
        try:
            datos_resumen = cotizar_receta(
                empresa, form.cleaned_data, [fila for _, fila in vigentes], margen.clean(request.POST.get('margen', '40')),
            )
        except ValidationError as error:
            return JsonResponse({'error': ' '.join(error.messages)}, status=400)
        datos_resumen['lineas'] = {
            i: linea for (i, _), linea in zip(vigentes, datos_resumen['lineas'])
        }
        return JsonResponse(datos_resumen)

    if request.method == 'POST' and form.is_valid() and ingredientes.is_valid():
        campos = form.cleaned_data
        try:
            version = publicar_receta(
                empresa, request.user, campos['producto'].pk,
                [f.cleaned_data for f in ingredientes if f.cleaned_data and not f.cleaned_data['DELETE']],
                porciones=campos['porciones'], minutos=campos['minutos'], instrucciones=campos['instrucciones'],
                rendimiento_bruto=campos['rendimiento_bruto'], rendimiento_neto=campos['rendimiento_neto'],
            )
        except ValidationError as error:
            form.add_error(None, error)
        else:
            messages.success(request, 'Versión de receta guardada.')
            return redirect('gastronomia:receta_detalle', pk=version.pk)
    return render(request, 'gastronomia/receta_form.html', {
        'form': form, 'ingredientes': ingredientes, 'seccion_activa': 'gastronomia',
        'catalogo_receta': catalogo_receta(form.fields['producto'].queryset),
        'moneda_receta': empresa.moneda,
        'editando_receta': anterior is not None,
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


@login_required
@requiere_modulo('gastronomia')
@require_safe
def lotes(request):
    empresa = empresa_autorizada(request, 'gastronomia.lotes')
    hoy = timezone.localdate()
    limite = hoy + timedelta(days=7)
    filtro = request.GET.get('q', '').strip()[:100]
    existencias = estado_existencias(empresa)
    visibles = LoteGastronomico.objects.filter(
        existencia__in=existencias_de(empresa),
    ).select_related('existencia__producto', 'existencia__bodega')
    if filtro:
        visibles = visibles.filter(
            Q(codigo__icontains=filtro) | Q(existencia__producto__nombre__icontains=filtro)
            | Q(existencia__bodega__nombre__icontains=filtro),
        )
    alertas = productos_de(empresa).filter(stock_minimo__gt=0, stock__lte=F('stock_minimo'))
    form = FefoForm(request.GET if 'cantidad' in request.GET else None, empresa=empresa)
    propuesta = []
    if form.is_bound and form.is_valid():
        try:
            propuesta = proponer_fefo(empresa, form.cleaned_data['existencia'].pk, form.cleaned_data['cantidad'])
        except ValidationError as error:
            form.add_error(None, error)
    return render(request, 'gastronomia/lotes.html', {
        'pagina': Paginator(visibles, 30).get_page(request.GET.get('page')),
        'filtro': filtro, 'hoy': hoy, 'limite': limite, 'form': form, 'propuesta': propuesta,
        'descuadres': existencias.filter(trazado__gt=0).exclude(diferencia=0)
        .order_by('producto__nombre', 'bodega__nombre')[:20],
        'alertas_stock': alertas[:20], 'seccion_activa': 'gastronomia',
    })


@login_required
@requiere_modulo('gastronomia')
@require_http_methods(['GET', 'POST'])
def lote_form(request, pk=None):
    empresa = empresa_autorizada(request, 'gastronomia.lotes')
    lote = get_object_or_404(LoteGastronomico, pk=pk, existencia__in=existencias_de(empresa)) if pk else None
    form = LoteForm(request.POST if request.method == 'POST' else None, empresa=empresa, instance=lote)
    if request.method == 'POST' and form.is_valid():
        datos = form.cleaned_data
        try:
            guardar_lote(empresa, request.user, datos['existencia'].pk, codigo=datos['codigo'],
                         cantidad=datos['cantidad'], elaboracion=datos['elaboracion'],
                         vencimiento=datos['vencimiento'], lote_id=pk)
        except ValidationError as error:
            form.add_error(None, error)
        else:
            messages.success(request, 'Trazabilidad de lote guardada.')
            return redirect('gastronomia:lotes')
    return render(request, 'gastronomia/lote_form.html', {'form': form, 'seccion_activa': 'gastronomia'})

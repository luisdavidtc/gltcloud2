"""
Vistas de Ajustes de inventario y del historial de movimientos (kardex).

La lógica vive en `inventory.services.crear_ajuste`; aquí solo se valida quién
puede hacer qué y se muestran las pantallas. Todo se filtra por la empresa
activa (la matriz o una sucursal): nunca se ve ni se ajusta el inventario de
otra empresa. Los registros son de solo lectura: no hay vistas para editar ni
borrar ajustes o movimientos; un error se corrige con un ajuste nuevo.
"""

import uuid
from datetime import date

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Q
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_GET

from accounts.decorators import role_required
from core.modulos import requiere_modulo

from . import services
from .cantidades import cantidad_json
from .models import AjusteInventario, Bodega, MovimientoInventario, ProductoEmpresa

ROLES_VER = ('admin', 'inventario', 'gerente')
ROLES_AJUSTAR = ('admin', 'inventario')


def _fecha(valor):
    try:
        return date.fromisoformat(valor) if valor else None
    except ValueError:
        return None


def _paginar(request, qs):
    pagina = Paginator(qs, 25).get_page(request.GET.get('page'))
    params = request.GET.copy()
    params.pop('page', None)
    return pagina, params.urlencode()


def _filtrar_fechas(request, qs, campo='fecha'):
    desde, hasta = _fecha(request.GET.get('desde')), _fecha(request.GET.get('hasta'))
    if desde:
        qs = qs.filter(**{f'{campo}__date__gte': desde})
    if hasta:
        qs = qs.filter(**{f'{campo}__date__lte': hasta})
    return qs


@login_required
@role_required(*ROLES_VER)
@requiere_modulo('inventario')
def ajuste_list(request):
    empresa = request.empresa
    qs = AjusteInventario.objects.filter(empresa=empresa).select_related('producto', 'usuario', 'bodega')
    q = request.GET.get('q', '').strip()
    if q:
        qs = qs.filter(Q(producto__nombre__icontains=q) | Q(producto__codigo__icontains=q)
                       | Q(observaciones__icontains=q))
    tipo = request.GET.get('tipo', '')
    if tipo in AjusteInventario.Tipo.values:
        qs = qs.filter(tipo=tipo)
    motivo = request.GET.get('motivo', '')
    if motivo in AjusteInventario.Motivo.values:
        qs = qs.filter(motivo=motivo)
    qs = _filtrar_fechas(request, qs)
    pagina, querystring = _paginar(request, qs.order_by('-fecha', '-id'))
    return render(request, 'inventory/ajuste_list.html', {
        'titulo': 'Ajustes de inventario', 'seccion_activa': 'inventario', 'empresa': empresa,
        'pagina': pagina, 'querystring': querystring,
        'filtros': {'q': q, 'tipo': tipo, 'motivo': motivo,
                    'desde': request.GET.get('desde', ''), 'hasta': request.GET.get('hasta', '')},
        'tipos': AjusteInventario.Tipo.choices, 'motivos': AjusteInventario.Motivo.choices,
        'conteo_abierto': services.conteo_abierto(empresa),
    })


@login_required
@role_required(*ROLES_VER)
@requiere_modulo('inventario')
def ajuste_detail(request, pk):
    ajuste = get_object_or_404(
        AjusteInventario.objects.select_related('producto', 'usuario', 'movimiento', 'bodega'),
        pk=pk, empresa=request.empresa,
    )
    return render(request, 'inventory/ajuste_detail.html', {
        'titulo': ajuste.codigo, 'seccion_activa': 'inventario', 'ajuste': ajuste,
    })


@login_required
@role_required(*ROLES_AJUSTAR)
@requiere_modulo('inventario')
def ajuste_create(request):
    empresa = request.empresa
    from . import bodegas as bodegas_services
    bodegas_services.conciliar_empresa(empresa)
    bodegas = Bodega.objects.filter(empresa=empresa, activa=True).order_by('-es_principal', 'nombre')
    datos = {'producto_id': '', 'tipo': request.GET.get('tipo', ''), 'cantidad': '', 'motivo': '',
             'observaciones': '', 'costo_unitario': '', 'bodega_id': request.GET.get('bodega', '')}
    if datos['tipo'] not in AjusteInventario.Tipo.values:
        datos['tipo'] = ''
    if request.method == 'POST':
        datos.update({k: request.POST.get(k, '').strip() for k in datos})
        try:
            pe = (ProductoEmpresa.objects.select_related('producto')
                  .filter(empresa=empresa, activo=True, producto_id=int(datos['producto_id'] or 0)).first())
            if pe is None:
                raise ValueError('Elige un producto de tu inventario.')
            bodega = bodegas.filter(pk=int(datos['bodega_id'])).first() if datos['bodega_id'].isdigit() else None
            if datos['bodega_id'] and bodega is None:
                raise ValueError('Elige una bodega activa de esta empresa.')
            ajuste, creado = services.crear_ajuste(
                empresa, request.user, pe.producto, datos['tipo'], datos['cantidad'], datos['motivo'],
                observaciones=datos['observaciones'], costo_unitario=datos['costo_unitario'] or None,
                referencia=request.POST.get('referencia', ''), bodega=bodega,
            )
        except ValueError as e:
            messages.error(request, str(e))
        else:
            if creado:
                messages.success(
                    request,
                    f'Ajuste {ajuste.codigo} registrado: {ajuste.producto.nombre} pasó de '
                    f'{ajuste.stock_anterior} a {ajuste.stock_posterior} unidad(es) en "{ajuste.bodega.nombre}".',
                )
            else:
                messages.info(request, f'Ese ajuste ya estaba registrado ({ajuste.codigo}); no se repitió.')
            return redirect('inventory:ajuste_detail', pk=ajuste.pk)
    return render(request, 'inventory/ajuste_form.html', {
        'titulo': 'Nuevo ajuste', 'seccion_activa': 'inventario', 'datos': datos,
        'tipos': AjusteInventario.Tipo.choices, 'motivos': AjusteInventario.Motivo.choices,
        'referencia': uuid.uuid4().hex, 'bodegas': bodegas,
        'conteo_abierto': services.conteo_abierto(empresa),
    })


@login_required
@role_required(*ROLES_AJUSTAR)
@requiere_modulo('inventario')
@require_GET
def ajuste_producto_search(request):
    """Búsqueda de productos de la empresa activa para el formulario."""
    q = request.GET.get('q', '').strip()
    qs = ProductoEmpresa.objects.filter(empresa=request.empresa, activo=True)
    qs = qs.select_related('producto')
    if request.GET.get('id', '').isdigit():
        qs = qs.filter(producto_id=int(request.GET['id']))
    if q:
        qs = qs.filter(Q(producto__nombre__icontains=q) | Q(producto__codigo__icontains=q)
                       | Q(producto__codigo_barras__icontains=q))
    from . import bodegas as bodegas_services
    from .models import ExistenciaBodega
    bodegas_services.conciliar_empresa(request.empresa)
    pes = list(qs.order_by('producto__nombre')[:20])
    por_bodega = {}
    for e in ExistenciaBodega.objects.filter(empresa=request.empresa, producto_id__in=[p.producto_id for p in pes]):
        por_bodega.setdefault(e.producto_id, {})[str(e.bodega_id)] = cantidad_json(e.stock)
    return JsonResponse({'resultados': [
        {'id': pe.producto_id, 'nombre': pe.producto.nombre, 'codigo': pe.producto.codigo,
         'stock': cantidad_json(pe.stock), 'unidad_medida': pe.producto.unidad_medida, 'costo': str(pe.costo_promedio), 'por_bodega': por_bodega.get(pe.producto_id, {})}
        for pe in pes
    ]})


@login_required
@role_required(*ROLES_VER)
@requiere_modulo('inventario')
def movimiento_list(request):
    """Historial (kardex) de la empresa activa: todos los cambios de stock."""
    empresa = request.empresa
    qs = MovimientoInventario.objects.filter(empresa=empresa).select_related('producto', 'usuario', 'bodega')
    producto = None
    pid = request.GET.get('producto', '')
    if pid.isdigit():
        qs = qs.filter(producto_id=int(pid))
        producto = ProductoEmpresa.objects.filter(empresa=empresa, producto_id=int(pid)).select_related('producto').first()
    bodega_id = request.GET.get('bodega', '')
    if bodega_id.isdigit():
        qs = qs.filter(bodega_id=int(bodega_id))
    q = request.GET.get('q', '').strip()
    if q:
        qs = qs.filter(Q(producto__nombre__icontains=q) | Q(producto__codigo__icontains=q)
                       | Q(documento__icontains=q) | Q(detalle__icontains=q))
    origen = request.GET.get('origen', '')
    if origen in MovimientoInventario.Origen.values:
        qs = qs.filter(origen=origen)
    sentido = request.GET.get('sentido', '')
    if sentido == 'entrada':
        qs = qs.filter(cantidad__gt=0)
    elif sentido == 'salida':
        qs = qs.filter(cantidad__lt=0)
    qs = _filtrar_fechas(request, qs)
    pagina, querystring = _paginar(request, qs.order_by('-fecha', '-id'))
    return render(request, 'inventory/movimiento_list.html', {
        'titulo': 'Movimientos de inventario', 'seccion_activa': 'inventario', 'empresa': empresa,
        'pagina': pagina, 'querystring': querystring, 'producto': producto,
        'bodegas': Bodega.objects.filter(empresa=empresa).order_by('-es_principal', 'nombre'),
        'filtros': {'q': q, 'origen': origen, 'sentido': sentido, 'producto': pid if producto else '',
                    'bodega': bodega_id if bodega_id.isdigit() else '',
                    'desde': request.GET.get('desde', ''), 'hasta': request.GET.get('hasta', '')},
        'origenes': MovimientoInventario.Origen.choices,
    })

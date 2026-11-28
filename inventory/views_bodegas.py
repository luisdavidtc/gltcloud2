"""
Vistas de Bodegas: administración, existencias por bodega, traslados entre
bodegas y su historial.

Todo se filtra por la empresa activa (matriz o sucursal): una bodega pertenece
a UNA empresa y nunca se ve ni se usa desde otra. La lógica vive en
`inventory.bodegas`; aquí solo se controla quién puede hacer qué y se muestran
las pantallas. Las operaciones que cambian datos son siempre POST.
"""

import uuid

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Count, Q, Sum
from django.db.models.functions import Coalesce
from decimal import Decimal
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from accounts.decorators import role_required
from core.modulos import requiere_modulo

from . import bodegas as servicio
from .models import Bodega, ExistenciaBodega, MovimientoInventario, ProductoEmpresa, TrasladoBodega
from .views_ajustes import ROLES_AJUSTAR, ROLES_VER, _filtrar_fechas, _paginar

ROLES_GESTIONAR = ROLES_AJUSTAR


def _bodega(request, pk):
    return get_object_or_404(Bodega, pk=pk, empresa=request.empresa)


def _error(request, e):
    messages.error(request, str(e))


# ---------------------------------------------------------------------------
# Bodegas
# ---------------------------------------------------------------------------

@login_required
@role_required(*ROLES_VER)
@requiere_modulo('inventario')
def bodega_list(request):
    empresa = request.empresa
    servicio.conciliar_empresa(empresa)          # garantiza principal y cuadratura
    estado = request.GET.get('estado', 'activas')
    qs = Bodega.objects.filter(empresa=empresa)
    if estado == 'activas':
        qs = qs.filter(activa=True)
    elif estado == 'inactivas':
        qs = qs.filter(activa=False)
    qs = qs.annotate(
        unidades=Coalesce(Sum('existencias__stock'), Decimal('0')),
        referencias=Count('existencias', filter=Q(existencias__stock__gt=0)),
    ).order_by('-es_principal', 'nombre')
    return render(request, 'inventory/bodega_list.html', {
        'titulo': 'Bodegas', 'seccion_activa': 'inventario', 'empresa': empresa,
        'bodegas': qs, 'estado': estado,
        'hay_varias': Bodega.objects.filter(empresa=empresa, activa=True).count() > 1,
    })


@login_required
@role_required(*ROLES_GESTIONAR)
@requiere_modulo('inventario')
def bodega_create(request):
    datos = {'nombre': '', 'codigo': '', 'direccion': '', 'observaciones': '', 'es_principal': ''}
    if request.method == 'POST':
        datos.update({k: request.POST.get(k, '').strip() for k in datos})
        try:
            b = servicio.crear_bodega(
                request.empresa, request.user, datos['nombre'], codigo=datos['codigo'],
                direccion=datos['direccion'], observaciones=datos['observaciones'],
                es_principal=bool(datos['es_principal']),
            )
        except ValueError as e:
            _error(request, e)
        else:
            messages.success(request, f'Bodega "{b.nombre}" creada.')
            return redirect('inventory:bodega_detail', pk=b.pk)
    return render(request, 'inventory/bodega_form.html', {
        'titulo': 'Nueva bodega', 'seccion_activa': 'inventario', 'datos': datos, 'bodega': None,
    })


@login_required
@role_required(*ROLES_GESTIONAR)
@requiere_modulo('inventario')
def bodega_edit(request, pk):
    bodega = _bodega(request, pk)
    datos = {'nombre': bodega.nombre, 'codigo': bodega.codigo, 'direccion': bodega.direccion,
             'observaciones': bodega.observaciones}
    if request.method == 'POST':
        datos.update({k: request.POST.get(k, '').strip() for k in datos})
        try:
            servicio.editar_bodega(bodega, nombre=datos['nombre'], codigo=datos['codigo'],
                                   direccion=datos['direccion'], observaciones=datos['observaciones'])
        except ValueError as e:
            _error(request, e)
        else:
            messages.success(request, 'Bodega actualizada.')
            return redirect('inventory:bodega_detail', pk=bodega.pk)
    return render(request, 'inventory/bodega_form.html', {
        'titulo': f'Editar {bodega.nombre}', 'seccion_activa': 'inventario', 'datos': datos, 'bodega': bodega,
    })


@login_required
@role_required(*ROLES_VER)
@requiere_modulo('inventario')
def bodega_detail(request, pk):
    empresa = request.empresa
    bodega = _bodega(request, pk)
    servicio.conciliar_empresa(empresa)
    q = request.GET.get('q', '').strip()
    solo_con_stock = request.GET.get('con_stock') == '1'
    existencias = (ExistenciaBodega.objects.filter(bodega=bodega).select_related('producto'))
    if q:
        existencias = existencias.filter(Q(producto__nombre__icontains=q) | Q(producto__codigo__icontains=q))
    if solo_con_stock:
        existencias = existencias.filter(stock__gt=0)
    pagina, querystring = _paginar(request, existencias.order_by('producto__nombre'))
    return render(request, 'inventory/bodega_detail.html', {
        'titulo': bodega.nombre, 'seccion_activa': 'inventario', 'bodega': bodega, 'empresa': empresa,
        'pagina': pagina, 'querystring': querystring, 'q': q, 'con_stock': solo_con_stock,
        'unidades': servicio.unidades_en_bodega(bodega),
        'movimientos': MovimientoInventario.objects.filter(empresa=empresa, bodega=bodega)
                       .select_related('producto', 'usuario').order_by('-fecha', '-id')[:10],
        'traslados': TrasladoBodega.objects.filter(empresa=empresa).filter(Q(origen=bodega) | Q(destino=bodega))
                     .select_related('producto', 'origen', 'destino', 'usuario').order_by('-fecha', '-id')[:5],
        'otras_activas': Bodega.objects.filter(empresa=empresa, activa=True).exclude(pk=bodega.pk).exists(),
    })


@login_required
@role_required(*ROLES_GESTIONAR)
@requiere_modulo('inventario')
@require_POST
def bodega_principal(request, pk):
    bodega = _bodega(request, pk)
    try:
        servicio.establecer_principal(bodega)
    except ValueError as e:
        _error(request, e)
    else:
        messages.success(request, f'"{bodega.nombre}" es ahora la bodega principal.')
    return redirect('inventory:bodega_detail', pk=bodega.pk)


@login_required
@role_required(*ROLES_GESTIONAR)
@requiere_modulo('inventario')
@require_POST
def bodega_toggle(request, pk):
    bodega = _bodega(request, pk)
    try:
        if bodega.activa:
            servicio.desactivar_bodega(bodega)
            messages.success(request, f'Bodega "{bodega.nombre}" desactivada.')
        else:
            servicio.reactivar_bodega(bodega)
            messages.success(request, f'Bodega "{bodega.nombre}" activada.')
    except ValueError as e:
        _error(request, e)
    return redirect('inventory:bodega_detail', pk=bodega.pk)


@login_required
@role_required(*ROLES_GESTIONAR)
@requiere_modulo('inventario')
@require_POST
def bodega_asignar(request, pk):
    bodega = _bodega(request, pk)
    try:
        pe = (ProductoEmpresa.objects.select_related('producto')
              .filter(empresa=request.empresa, activo=True, producto_id=int(request.POST.get('producto_id') or 0)).first())
        if pe is None:
            raise ValueError('Elige un producto de tu inventario.')
        _, creada = servicio.asignar_producto(bodega, pe.producto)
    except ValueError as e:
        _error(request, e)
    else:
        messages.success(request, f'"{pe.producto.nombre}" asignado a la bodega.' if creada
                         else 'Ese producto ya estaba asignado a la bodega.')
    return redirect('inventory:bodega_detail', pk=bodega.pk)


@login_required
@role_required(*ROLES_GESTIONAR)
@requiere_modulo('inventario')
@require_POST
def bodega_quitar(request, pk):
    bodega = _bodega(request, pk)
    try:
        existencia = get_object_or_404(ExistenciaBodega, bodega=bodega, pk=int(request.POST.get('existencia_id') or 0))
        servicio.quitar_producto(bodega, existencia.producto)
    except ValueError as e:
        _error(request, e)
    else:
        messages.success(request, 'Producto quitado de la bodega.')
    return redirect('inventory:bodega_detail', pk=bodega.pk)


# ---------------------------------------------------------------------------
# Traslados entre bodegas
# ---------------------------------------------------------------------------

@login_required
@role_required(*ROLES_GESTIONAR)
@requiere_modulo('inventario')
def bodega_trasladar(request):
    empresa = request.empresa
    servicio.conciliar_empresa(empresa)
    bodegas = Bodega.objects.filter(empresa=empresa, activa=True).order_by('-es_principal', 'nombre')
    datos = {'producto_id': request.GET.get('producto', ''), 'origen': request.GET.get('origen', ''),
             'destino': '', 'cantidad': '', 'observaciones': ''}
    if request.method == 'POST':
        datos.update({k: request.POST.get(k, '').strip() for k in datos})
        try:
            pe = (ProductoEmpresa.objects.select_related('producto')
                  .filter(empresa=empresa, activo=True, producto_id=int(datos['producto_id'] or 0)).first())
            if pe is None:
                raise ValueError('Elige un producto de tu inventario.')
            origen = bodegas.filter(pk=int(datos['origen'] or 0)).first()
            destino = bodegas.filter(pk=int(datos['destino'] or 0)).first()
            if origen is None or destino is None:
                raise ValueError('Elige la bodega de origen y la de destino (activas).')
            t, creado = servicio.trasladar_entre_bodegas(
                empresa, request.user, pe.producto, origen, destino, datos['cantidad'],
                observaciones=datos['observaciones'], referencia=request.POST.get('referencia', ''),
            )
        except ValueError as e:
            _error(request, e)
        else:
            messages.success(request, (
                f'Traslado {t.codigo} registrado: {t.cantidad} × {t.producto.nombre} de "{t.origen.nombre}" '
                f'a "{t.destino.nombre}".') if creado else f'Ese traslado ya estaba registrado ({t.codigo}).')
            return redirect('inventory:traslado_bodega_list')
    return render(request, 'inventory/bodega_trasladar.html', {
        'titulo': 'Trasladar entre bodegas', 'seccion_activa': 'inventario', 'bodegas': bodegas,
        'datos': datos, 'referencia': uuid.uuid4().hex,
    })


@login_required
@role_required(*ROLES_VER)
@requiere_modulo('inventario')
def traslado_bodega_list(request):
    empresa = request.empresa
    qs = TrasladoBodega.objects.filter(empresa=empresa).select_related('producto', 'origen', 'destino', 'usuario')
    q = request.GET.get('q', '').strip()
    if q:
        qs = qs.filter(Q(producto__nombre__icontains=q) | Q(producto__codigo__icontains=q))
    bodega = request.GET.get('bodega', '')
    if bodega.isdigit():
        qs = qs.filter(Q(origen_id=int(bodega)) | Q(destino_id=int(bodega)))
    qs = _filtrar_fechas(request, qs)
    pagina, querystring = _paginar(request, qs.order_by('-fecha', '-id'))
    return render(request, 'inventory/traslado_bodega_list.html', {
        'titulo': 'Traslados entre bodegas', 'seccion_activa': 'inventario', 'empresa': empresa,
        'pagina': pagina, 'querystring': querystring,
        'bodegas': Bodega.objects.filter(empresa=empresa).order_by('nombre'),
        'filtros': {'q': q, 'bodega': bodega, 'desde': request.GET.get('desde', ''),
                    'hasta': request.GET.get('hasta', '')},
    })


# ---------------------------------------------------------------------------
# Existencias por bodega (consulta)
# ---------------------------------------------------------------------------

@login_required
@role_required(*ROLES_VER)
@requiere_modulo('inventario')
def existencia_list(request):
    empresa = request.empresa
    servicio.conciliar_empresa(empresa)
    qs = ExistenciaBodega.objects.filter(empresa=empresa).select_related('producto', 'bodega')
    q = request.GET.get('q', '').strip()
    if q:
        qs = qs.filter(Q(producto__nombre__icontains=q) | Q(producto__codigo__icontains=q))
    bodega = request.GET.get('bodega', '')
    if bodega.isdigit():
        qs = qs.filter(bodega_id=int(bodega))
    if request.GET.get('con_stock', '1') == '1':
        qs = qs.filter(stock__gt=0)
    pagina, querystring = _paginar(request, qs.order_by('producto__nombre', 'bodega__nombre'))
    return render(request, 'inventory/existencia_list.html', {
        'titulo': 'Existencias por bodega', 'seccion_activa': 'inventario', 'empresa': empresa,
        'pagina': pagina, 'querystring': querystring,
        'bodegas': Bodega.objects.filter(empresa=empresa).order_by('-es_principal', 'nombre'),
        'filtros': {'q': q, 'bodega': bodega, 'con_stock': request.GET.get('con_stock', '1')},
    })

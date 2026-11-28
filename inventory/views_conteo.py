"""
Vistas del Conteo físico de inventario. La lógica vive en
`inventory.services`; aquí solo se valida quién puede hacer qué.

Permisos (siempre en backend): solo el administrador del grupo de la
empresa principal (matriz) —el dueño— y solo sobre la empresa activa (la
matriz o una de sus sucursales). Un conteo es de una sola empresa; cada
empresa se cuenta por separado. Las acciones que cambian datos son POST y
todo conteo se busca filtrado por la empresa activa (404 si es de otra).
"""

from functools import wraps

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import Q, Sum
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from accounts.decorators import rol_efectivo
from core.modulos import requiere_modulo

from . import services
from .models import Category, ConteoFisico, ConteoFisicoLinea
from .pdf_conteo import pdf_conteo


def puede_contar(request):
    """Admin del grupo de la matriz, sobre la empresa activa de ese grupo."""
    usuario, empresa = request.user, getattr(request, 'empresa', None)
    if not usuario.is_authenticated or empresa is None:
        return False
    if usuario.is_superuser:
        return True
    return (
        rol_efectivo(request) == usuario.Roles.ADMIN
        and usuario.empresa_id is not None
        and usuario.empresa_id == services.grupo_de(empresa)
    )


def conteo_admin_required(view):
    @wraps(view)
    def _wrapped(request, *args, **kwargs):
        if not puede_contar(request):
            messages.error(request, 'Solo el administrador de la empresa principal puede hacer conteos de inventario.')
            raise PermissionDenied
        return view(request, *args, **kwargs)
    return _wrapped


def _conteo(request, pk):
    return get_object_or_404(ConteoFisico.objects.select_related('categoria', 'creado_por'),
                             pk=pk, empresa=request.empresa)


def _volver(conteo):
    return redirect('inventory:conteo_detail', pk=conteo.pk)


@login_required
@requiere_modulo('inventario')
@conteo_admin_required
def conteo_list(request):
    empresa = request.empresa
    return render(request, 'inventory/conteo_list.html', {
        'titulo': 'Conteo físico', 'seccion_activa': 'inventario', 'empresa': empresa,
        'abierto': services.conteo_abierto(empresa),
        'categorias': Category.objects.filter(empresa=empresa).order_by('nombre'),
    })


@login_required
@requiere_modulo('inventario')
@conteo_admin_required
@require_POST
def conteo_iniciar(request):
    empresa = request.empresa
    categoria = None
    if request.POST.get('alcance') == ConteoFisico.Alcance.CATEGORIA:
        categoria = Category.objects.filter(pk=request.POST.get('categoria') or 0, empresa=empresa).first()
        if categoria is None:
            messages.error(request, 'Elige una categoría válida.')
            return redirect('inventory:conteo_list')
    try:
        conteo = services.iniciar_conteo(empresa, request.user, categoria, request.POST.get('observaciones', ''))
    except ValueError as e:
        messages.error(request, str(e))
        return redirect('inventory:conteo_list')
    messages.success(request, 'Conteo iniciado. Mientras esté abierto no se puede facturar en esta empresa.')
    return _volver(conteo)


@login_required
@requiere_modulo('inventario')
@conteo_admin_required
def conteo_detail(request, pk):
    conteo = _conteo(request, pk)
    lineas = conteo.lineas.select_related('producto')
    q = request.GET.get('q', '').strip()
    if q:
        lineas = lineas.filter(Q(producto__nombre__icontains=q) | Q(producto__codigo__icontains=q))
    if request.GET.get('solo') == 'pendientes':
        lineas = lineas.filter(cantidad_contada__isnull=True)
    elif request.GET.get('solo') == 'diferencias':
        lineas = [l for l in lineas if l.cantidad_contada is not None
                  and l.cantidad_contada != l.stock_sistema]
    pagina = Paginator(lineas, 50).get_page(request.GET.get('page'))
    params = request.GET.copy()
    params.pop('page', None)

    todas = conteo.lineas.all()
    total = len(todas)
    contadas = sum(1 for l in todas if l.cantidad_contada is not None)
    con_dif = sum(1 for l in todas if l.cantidad_contada is not None and l.cantidad_contada != l.stock_sistema)
    resumen = None
    if conteo.estado == ConteoFisico.Estado.APROBADO:
        resumen = {
            'faltante': -(conteo.lineas.filter(valor_diferencia__lt=0).aggregate(s=Sum('valor_diferencia'))['s'] or 0),
            'sobrante': conteo.lineas.filter(valor_diferencia__gt=0).aggregate(s=Sum('valor_diferencia'))['s'] or 0,
        }
    return render(request, 'inventory/conteo_detail.html', {
        'titulo': f'Conteo #{conteo.pk}', 'seccion_activa': 'inventario',
        'conteo': conteo, 'pagina': pagina, 'querystring': params.urlencode(),
        'filtros': {'q': q, 'solo': request.GET.get('solo', '')},
        'abierto': conteo.estado == ConteoFisico.Estado.ABIERTO,
        'total': total, 'contadas': contadas, 'con_diferencia': con_dif, 'resumen': resumen,
    })


def _post_conteo(request, pk, accion, exito):
    """Patrón común de las acciones POST sobre un conteo abierto."""
    conteo = _conteo(request, pk)
    try:
        resultado = accion(conteo)
    except ValueError as e:
        messages.error(request, str(e))
    else:
        messages.success(request, exito(resultado))
    return _volver(conteo)


@login_required
@requiere_modulo('inventario')
@conteo_admin_required
@require_POST
def conteo_guardar(request, pk):
    cantidades = {k[5:]: v for k, v in request.POST.items() if k.startswith('cant_') and k[5:].isdigit()}
    return _post_conteo(
        request, pk,
        lambda c: services.registrar_cantidades(c, request.empresa, cantidades),
        lambda n: f'Cantidades guardadas ({n} producto(s)).',
    )


@login_required
@requiere_modulo('inventario')
@conteo_admin_required
@require_POST
def conteo_recontar(request, pk):
    linea = request.POST.get('linea', '')
    return _post_conteo(
        request, pk,
        lambda c: services.marcar_recontar(c, request.empresa, int(linea) if linea.isdigit() else None),
        lambda n: f'{n} producto(s) enviados a recontar.',
    )


@login_required
@requiere_modulo('inventario')
@conteo_admin_required
@require_POST
def conteo_aprobar(request, pk):
    return _post_conteo(
        request, pk,
        lambda c: services.aprobar_conteo(c, request.user, request.empresa),
        lambda c: 'Conteo aprobado: el inventario quedó ajustado y la facturación se habilitó de nuevo.',
    )


@login_required
@requiere_modulo('inventario')
@conteo_admin_required
@require_POST
def conteo_cancelar(request, pk):
    return _post_conteo(
        request, pk,
        lambda c: services.cancelar_conteo(c, request.user, request.empresa),
        lambda c: 'Conteo cancelado; el inventario no se modificó.',
    )


@login_required
@requiere_modulo('inventario')
@conteo_admin_required
def conteo_pdf(request, pk):
    return pdf_conteo(_conteo(request, pk))


@login_required
@requiere_modulo('inventario')
@conteo_admin_required
def conteo_historial(request):
    qs = ConteoFisico.objects.filter(empresa=request.empresa).exclude(
        estado=ConteoFisico.Estado.ABIERTO).select_related('categoria', 'creado_por', 'resuelto_por')
    return render(request, 'inventory/conteo_historial.html', {
        'titulo': 'Historial de conteos', 'seccion_activa': 'inventario',
        'pagina': Paginator(qs, 25).get_page(request.GET.get('page')),
    })

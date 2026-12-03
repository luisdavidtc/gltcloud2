from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_http_methods

from core.modulos import requiere_modulo
from inventory.models import Category
from security.decorators import requiere_acceso_seguro

from .models import PerfilContableInventario
from .perfiles import PerfilInventarioForm
from .permissions import contabilidad_required
from .tenant_utils import obtener_empresa_actual


@login_required
@contabilidad_required
@requiere_modulo('contabilidad')
@requiere_acceso_seguro('contabilidad')
@require_http_methods(['GET', 'POST'])
@transaction.atomic
def perfiles_inventario(request):
    empresa = obtener_empresa_actual(request)
    categorias = Category.objects.filter(
        Q(empresa=empresa) | Q(disponibilidad__empresa=empresa, disponibilidad__activo=True),
    ).distinct().order_by('nombre', 'pk')
    categoria = None
    formulario = None
    categoria_id = request.POST.get('categoria') if request.method == 'POST' else request.GET.get('categoria')
    if categoria_id is not None:
        if not categoria_id.isascii() or not categoria_id.isdecimal() or len(categoria_id) > 18:
            raise Http404('Categoría inválida.')
        categoria = get_object_or_404(categorias, pk=categoria_id)
        if request.method == 'POST':
            Category.objects.select_for_update().get(pk=categoria.pk)
        perfil = PerfilContableInventario.objects.filter(empresa=empresa, categoria=categoria).first()
        formulario = PerfilInventarioForm(
            request.POST if request.method == 'POST' else None, empresa=empresa,
            instance=perfil or PerfilContableInventario(empresa=empresa, categoria=categoria),
        )
        if request.method == 'POST' and formulario.is_valid():
            formulario.save()
            messages.success(request, 'Perfil contable de la categoría guardado.')
            return redirect(f'{request.path}?categoria={categoria.pk}')
    return render(request, 'accounting/perfiles_inventario.html', {
        'categorias': categorias, 'categoria': categoria, 'perfil_contable': formulario,
        'seccion_activa': 'contabilidad',
    })

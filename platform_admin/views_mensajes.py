"""
Mensajes (pop-ups) del Superadministrador hacia los clientes. Gestión en
`/superadmin/mensajes/` (solo superadmin de plataforma); el cierre con la X
por parte del usuario vive en `urls_mensajes` (`/avisos/`). Todo lo que
cambia datos es POST.
"""

from django.contrib import messages
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST
from django.contrib.auth.decorators import login_required

from accounts.models import CustomUser

from .decorators import superadmin_required
from .forms import MensajePlataformaForm
from .models import MensajeDescartado, MensajePlataforma


@superadmin_required
def mensaje_list(request):
    estado = request.GET.get('estado', '')
    qs = MensajePlataforma.objects.prefetch_related('empresas')
    if estado in MensajePlataforma.Estado.values:
        qs = qs.filter(estado=estado)
    roles = dict(CustomUser.Roles.choices)
    filas = []
    for m in qs:
        filas.append({
            'm': m,
            'destino': 'Todas las empresas' if m.todas_las_empresas else ', '.join(e.nombre_comercial for e in m.empresas.all()),
            'roles': ', '.join(roles.get(r, r) for r in m.roles_lista) or 'Todos los roles',
            'vencido': m.estado == MensajePlataforma.Estado.PUBLICADO and not m.vigente,
        })
    return render(request, 'platform_admin/mensaje_list.html', {
        'filas': filas, 'estado_filtro': estado, 'estados': MensajePlataforma.Estado.choices,
        'seccion_activa': 'mensajes',
    })


def _guardar(request, instancia=None):
    form = MensajePlataformaForm(request.POST or None, request.FILES or None, instance=instancia)
    if request.method == 'POST' and form.is_valid():
        obj = form.save(commit=False)
        if instancia is None:
            obj.creado_por = request.user
        obj.save()
        form.save_m2m()
        messages.success(request, 'Mensaje guardado.')
        if 'previsualizar' in request.POST:
            return redirect('platform_admin:mensaje_preview', pk=obj.pk)
        return redirect('platform_admin:mensaje_list')
    return render(request, 'platform_admin/mensaje_form.html', {
        'form': form, 'mensaje': instancia, 'seccion_activa': 'mensajes',
    })


@superadmin_required
def mensaje_create(request):
    return _guardar(request)


@superadmin_required
def mensaje_update(request, pk):
    return _guardar(request, get_object_or_404(MensajePlataforma, pk=pk))


@superadmin_required
def mensaje_preview(request, pk):
    m = get_object_or_404(MensajePlataforma, pk=pk)
    return render(request, 'platform_admin/mensaje_preview.html', {'mensaje': m, 'seccion_activa': 'mensajes'})


def _cambiar_estado(request, pk, accion, exito):
    m = get_object_or_404(MensajePlataforma, pk=pk)
    accion(m)
    messages.success(request, exito)
    return redirect('platform_admin:mensaje_list')


@superadmin_required
@require_POST
def mensaje_publicar(request, pk):
    return _cambiar_estado(request, pk, lambda m: m.publicar(),
                           'Mensaje publicado: los usuarios lo verán al entrar al ERP.')


def _set_estado(estado):
    def _f(m):
        m.estado = estado
        m.save(update_fields=['estado'])
    return _f


@superadmin_required
@require_POST
def mensaje_pausar(request, pk):
    return _cambiar_estado(request, pk, _set_estado(MensajePlataforma.Estado.PAUSADO), 'Mensaje pausado.')


@superadmin_required
@require_POST
def mensaje_archivar(request, pk):
    return _cambiar_estado(request, pk, _set_estado(MensajePlataforma.Estado.ARCHIVADO), 'Mensaje archivado.')


# --- lado del usuario de la empresa (URLs en /avisos/) ---

@login_required
@require_POST
def mensaje_cerrar(request, pk):
    """El usuario cierra el aviso con la X: no se le vuelve a mostrar."""
    if request.user.is_superuser or getattr(request, 'empresa', None) is None:
        return JsonResponse({'ok': False}, status=403)
    m = get_object_or_404(MensajePlataforma, pk=pk, estado=MensajePlataforma.Estado.PUBLICADO)
    MensajeDescartado.objects.get_or_create(mensaje=m, usuario=request.user)
    return JsonResponse({'ok': True})

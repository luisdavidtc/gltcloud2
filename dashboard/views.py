"""Dashboard del local activo y fragmento de indicadores."""

from django.contrib.auth.decorators import login_required
from django.http import HttpResponse, HttpResponseForbidden
from django.shortcuts import redirect, render
from django.template.loader import get_template
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_safe

from tenants.onboarding import acceso, estado_inicial
from tenants.onboarding_pasos import pendientes

from .asistente import disponible as asistente_disponible
from .indicadores import indicadores, periodo_activo
from .tenant_utils import obtener_empresa_actual


@login_required
@never_cache
@require_safe
def index(request):
    if request.user.es_superadmin_plataforma and not getattr(request, 'modo_soporte', False):
        return redirect('platform_admin:dashboard')
    empresa = obtener_empresa_actual(request)
    if empresa is None:
        return HttpResponseForbidden("Selecciona una empresa autorizada para ver el Dashboard.")
    if request.GET.get('fragmento') == '1':
        plantilla = get_template('dashboard/indicadores.html')
        return HttpResponse(plantilla.render(indicadores(request)))
    completo = request.GET.get('vista') == 'completa'
    contexto = {
        'asistente_glt': asistente_disponible(request),
        'pasos_pendientes': pendientes(empresa, estado_inicial(empresa)) if acceso(request) else [],
        'hoy': timezone.localdate(), 'periodo': periodo_activo(request),
        'dias_grafico': '30' if request.GET.get('grafico') == '30' else '7',
        'seccion_activa': 'dashboard', 'completo': completo,
    }
    if completo:
        contexto.update(indicadores(request))
    return render(request, 'dashboard/index.html', contexto)

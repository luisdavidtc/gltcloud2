"""
Vistas de `tenants`: pantallas informativas de licencia vencida y
empresa suspendida/cancelada (Fase D, ver `tenants/middleware.py`), y
el cambio de empresa activa (Fase L, ver
`tenants/PLAN_CATALOGO_MAESTRO_MULTIEMPRESA.md`, sección 1.6).
"""

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import HttpResponseForbidden
from django.shortcuts import redirect, render
from django.utils.http import url_has_allowed_host_and_scheme

from .models import Empresa


@login_required
def licencia_vencida(request):
    """Pantalla a la que `EmpresaMiddleware` redirige cuando la
    suscripción de la empresa del usuario está vencida. La sesión sigue
    activa (nunca se cierra por esto): el usuario puede cerrar sesión o
    esperar a que el Superadministrador reactive/renueve su plan desde
    `/superadmin/`, pero no puede ver ningún dato de su empresa mientras
    tanto."""
    suscripcion = None
    if getattr(request, 'empresa', None) is not None:
        suscripcion = request.empresa.suscripciones.order_by('-fecha_creacion').first()
    return render(request, 'tenants/licencia_vencida.html', {'suscripcion': suscripcion})


@login_required
def empresa_suspendida(request):
    """Pantalla a la que `EmpresaMiddleware` redirige cuando
    `Empresa.estado` es "Suspendida" o "Cancelada" — típicamente por
    falta de pago, o por cualquier otra razón que el Superadministrador
    haya decidido al usar el botón "Suspender" de su panel. Igual que
    `licencia_vencida`: la sesión sigue activa, solo se bloquea el
    acceso a los datos de la empresa mientras dure la suspensión."""
    empresa = getattr(request, 'empresa', None)
    es_cancelada = empresa is not None and empresa.estado == Empresa.Estado.CANCELADA
    return render(request, 'tenants/empresa_suspendida.html', {
        'empresa': empresa,
        'es_cancelada': es_cancelada,
    })


@login_required
def cambiar_empresa_activa(request):
    """Cambia la empresa activa del usuario en su sesión (Fase L). Solo
    POST — nunca por GET, para que no quede como un link "clickeable"
    accidental. Valida server-side que la empresa pedida esté en
    `user.empresas_accesibles` (nunca confía en que el formulario solo
    mostró las opciones permitidas — ver plan, sección 9): un intento
    de cambiar hacia una empresa sin acceso devuelve 403, no un cambio
    silencioso ni un error genérico."""
    if request.method != 'POST':
        return HttpResponseForbidden('Método no permitido.')

    empresa_id = request.POST.get('empresa_id')
    empresa = request.user.empresas_accesibles.filter(pk=empresa_id).first()
    if empresa is None:
        return HttpResponseForbidden('No tienes acceso a esa empresa.')

    request.session['empresa_activa_id'] = empresa.pk
    messages.success(request, f'Ahora estás viendo: {empresa.nombre_comercial}.')

    from .programas import destino_programa

    programa = destino_programa(empresa)
    if programa:
        return redirect(programa)

    # `next` (opcional) permite, p. ej., ir al dashboard al entrar a una
    # sucursal en vez de volver a la pantalla desde donde se hizo clic.
    # Solo se acepta una ruta de este mismo sitio (nunca un host externo).
    destino = request.POST.get('next')
    if destino and not url_has_allowed_host_and_scheme(
        destino, allowed_hosts={request.get_host()}, require_https=request.is_secure(),
    ):
        destino = None
    destino = destino or request.META.get('HTTP_REFERER')
    if destino:
        return redirect(destino)
    return redirect('dashboard:index')

"""
Decoradores y mixins para el control de acceso por rol.

Fase 2 del rediseño multiempresa (ver
/tenants/PLAN_MULTIPRESA_DESDE_CERO.md, sección 9): el rol ya no es un
solo valor fijo por usuario (`CustomUser.role`) — un mismo usuario
puede tener un rol distinto en cada empresa a la que tiene acceso
(`tenants.models.EmpresaAcceso.rol`, ver `CustomUser.rol_en()`). Por eso estos decoradores leen
`request.rol_en_empresa` (lo resuelve `tenants.middleware.EmpresaMiddleware`
según la empresa activa de la sesión) en vez de `request.user.role`.

El Superadministrador de la plataforma sigue pasando siempre por
`is_superuser`, sin cambios: no tiene empresa activa
(`request.rol_en_empresa` es `None` para él), así que necesita seguir
teniendo su propio comodín aparte, igual que antes.
"""

from functools import wraps

from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.shortcuts import redirect

MENSAJE_SIN_PERMISO = (
    'No tienes permiso para realizar esta acción. '
    'Si crees que deberías poder hacerlo, pide al Dueño que lo habilite en Roles y privilegios.'
)


def _redirigir_sin_permiso(request, mensaje=None):
    """Mensaje amigable + vuelta a la página anterior (o al inicio)."""
    messages.error(request, mensaje or MENSAJE_SIN_PERMISO)
    referer = request.META.get('HTTP_REFERER')
    if referer:
        return redirect(referer)
    return redirect('index')


def privilegio_concedido(request):
    """True si `PrivilegiosMiddleware` ya verificó que el Dueño concedió a
    este usuario el privilegio de la URL actual (Roles y privilegios)."""
    return bool(getattr(request, 'privilegio_concedido', False))


def rol_efectivo(request):
    """El rol del usuario autenticado en su empresa activa — o `None`
    si no hay ninguna resuelta (Superadministrador, o una sesión sin
    ningún acceso vigente, caso ya cubierto por el propio middleware
    antes de que la vista llegue a ejecutarse). Punto único de lectura
    para no repetir `getattr(request, 'rol_en_empresa', None)` en cada
    decorador."""
    return getattr(request, 'rol_en_empresa', None)


def puede_compartir_catalogo(request):
    """True si el usuario puede compartir catálogo maestro (alcance
    SELECCIONADAS/TODAS) o iniciar una transferencia de inventario —
    solo un admin (o superusuario) de la empresa principal, ver
    `tenants/PLAN_CATALOGO_MAESTRO_MULTIEMPRESA.md`, sección 9:
    `request.empresa.es_principal` se revalida en cada request porque
    lo resuelve `EmpresaMiddleware`, nunca se confía en un valor
    guardado de una request anterior."""
    empresa = getattr(request, 'empresa', None)
    if empresa is None or not empresa.es_principal:
        return False
    usuario = request.user
    return usuario.is_superuser or rol_efectivo(request) == usuario.Roles.ADMIN


def role_required(*roles):
    """
    Decorador que restringe el acceso a una vista según los roles indicados.

    Los superusuarios y administradores siempre tienen acceso.
    Uso: @role_required('admin', 'vendedor')
    """

    def decorador(view_func):
        @wraps(view_func)
        def _wrapped(request, *args, **kwargs):
            if not request.user.is_authenticated:
                return redirect('accounts:login')
            usuario = request.user
            if usuario.is_superuser or privilegio_concedido(request) or rol_efectivo(request) in roles:
                return view_func(request, *args, **kwargs)
            return _redirigir_sin_permiso(request)
        return _wrapped

    return decorador


def admin_required(view_func):
    """Decorador que restringe el acceso solo a administradores."""

    @wraps(view_func)
    def _wrapped(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return redirect('accounts:login')
        usuario = request.user
        if usuario.is_superuser or privilegio_concedido(request) or rol_efectivo(request) == usuario.Roles.ADMIN:
            return view_func(request, *args, **kwargs)
        return _redirigir_sin_permiso(
            request,
            'Solo los administradores pueden acceder a esta sección.',
        )
    return _wrapped


class RoleRequiredMixin(LoginRequiredMixin):
    """
    Mixin para vistas basadas en clases que restringe el acceso por rol.

    Definir `allowed_roles` en la vista. Los administradores y superusuarios
    siempre tienen acceso.
    """

    allowed_roles = []

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return redirect('accounts:login')
        usuario = request.user
        rol = rol_efectivo(request)
        if (usuario.is_superuser or privilegio_concedido(request)
                or rol == usuario.Roles.ADMIN or rol in self.allowed_roles):
            return super().dispatch(request, *args, **kwargs)
        return _redirigir_sin_permiso(request)


class AdminRequiredMixin(LoginRequiredMixin):
    """Mixin que restringe el acceso solo a administradores."""

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return redirect('accounts:login')
        usuario = request.user
        if usuario.is_superuser or privilegio_concedido(request) or rol_efectivo(request) == usuario.Roles.ADMIN:
            return super().dispatch(request, *args, **kwargs)
        return _redirigir_sin_permiso(
            request,
            'Solo los administradores pueden acceder a esta sección.',
        )

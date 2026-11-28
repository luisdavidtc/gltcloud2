from django.core.exceptions import PermissionDenied
from accounts.decorators import privilegio_concedido, rol_efectivo
from core.modulos import empresa_tiene_modulo

def exigir(request, accion):
    empresa = getattr(request, 'empresa', None)
    if not request.user.is_authenticated or empresa is None:
        raise PermissionDenied('Se requiere usuario autenticado y empresa activa.')
    if not empresa_tiene_modulo(empresa, 'cotizaciones'):
        raise PermissionDenied('Cotizaciones no está activo para esta empresa.')
    # Misma política de core.permission_required_ui y roles del ERP.
    if not (request.user.is_superuser or privilegio_concedido(request)) and rol_efectivo(request) not in ('admin', 'vendedor'):
        raise PermissionDenied('Tu rol no puede utilizar cotizaciones.')
    if not (request.user.is_superuser or privilegio_concedido(request) or rol_efectivo(request) == 'admin' or
            request.user.has_perm('cotizaciones.' + accion)):
        raise PermissionDenied('No tienes permiso para esta operación.')
    return empresa

"""
Control de acceso de Gestión Municipal (FASE 1: solo estructura demostrativa).

Una pantalla municipal es accesible si se cumplen TODAS estas condiciones:

1. Hay sesión iniciada (la autenticación es la del ERP, sin cambios).
2. La vista previa está habilitada para toda la instalación
   (`settings.MUNICIPAL_VISTA_PREVIA`, apagada por defecto fuera de DEBUG)
   O la empresa activa tiene el módulo `gestion_municipal` activo
   (catálogo `platform_admin.Modulo`, ver `seed_modulos`).
3. El rol del usuario tiene el privilegio `municipal.ver`
   (`security/privilegios.py`; lo aplica `PrivilegiosMiddleware` por URL).

Esto es control de VISIBILIDAD de una interfaz demostrativa. No es todavía
aislamiento de datos municipales entre alcaldías: no existen datos reales.
"""

from functools import wraps

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied

from core.modulos import empresa_tiene_modulo

CODIGO_MODULO = 'gestion_municipal'


def municipal_habilitado(request):
    if getattr(settings, 'MUNICIPAL_VISTA_PREVIA', False):
        return True
    return empresa_tiene_modulo(getattr(request, 'empresa', None), CODIGO_MODULO)


def municipal_requerido(view_func):
    @wraps(view_func)
    @login_required
    def _wrapped(request, *args, **kwargs):
        if not municipal_habilitado(request):
            messages.error(
                request,
                'Gestión Municipal no está habilitada para tu empresa. '
                'Contacta al Superadministrador de la plataforma.',
            )
            raise PermissionDenied
        return view_func(request, *args, **kwargs)

    return _wrapped

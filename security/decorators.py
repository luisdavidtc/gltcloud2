"""
Decorador de vista para proteger un módulo con el flujo de código de
verificación (mismo patrón que `core.modulos.requiere_modulo` y
`core.permissions.permission_required_ui`: un decorador delgado que
delega la decisión real en `security.services`).
"""

from functools import wraps
from urllib.parse import urlencode

from django.shortcuts import redirect
from django.urls import reverse

from .services import obtener_modulo_protegido, requiere_verificacion


def requiere_acceso_seguro(codigo_modulo):
    """Uso:

        @requiere_acceso_seguro('contabilidad')
        def mi_vista(request):
            ...

    Si el módulo está marcado "Requiere token", el usuario no está
    exento por rol (Contador / Super Administrador) y no tiene ya una
    autorización vigente (últimos 30 minutos), redirige a la pantalla
    de verificación (`security:gate`) con `next` apuntando de vuelta a
    esta misma URL.
    """

    def decorador(view_func):
        @wraps(view_func)
        def _wrapped(request, *args, **kwargs):
            if not request.user.is_authenticated:
                return redirect('accounts:login')

            modulo = obtener_modulo_protegido(codigo_modulo)
            if not requiere_verificacion(request, modulo):
                return view_func(request, *args, **kwargs)

            url_gate = reverse('security:gate', args=[codigo_modulo])
            destino = request.get_full_path()
            return redirect(f'{url_gate}?{urlencode({"next": destino})}')

        return _wrapped

    return decorador

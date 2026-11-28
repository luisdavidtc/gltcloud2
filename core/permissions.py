"""
Permisos granulares para los módulos nuevos (Proveedores, Compras,
Cotizaciones), basados en el sistema de permisos nativo de Django
(auto-generado por modelo: add_x / change_x / delete_x / view_x, más
los permisos custom que definamos en cada Meta.permissions, como
'approve_purchase' o 'convert_quote').

Este decorador es un complemento de `accounts.decorators.role_required`,
no un reemplazo: `role_required` sigue controlando el acceso al módulo
por rol (admin/vendedor/tecnico), tal como ya funciona en el resto del
ERP; `permission_required_ui` permite además condicionar una acción
puntual a un permiso específico, sin tocar esa lógica existente.

Sigue el mismo patrón de mensajes/errores que los decoradores de
`accounts.decorators` para que el comportamiento se sienta idéntico al
resto del sistema.

Fase 2 del rediseño multiempresa: "administrador" ya no es un valor
fijo de `CustomUser` (`es_admin`) — se lee `rol_efectivo(request)`,
el rol de la empresa activa (ver `accounts/decorators.py`).
"""

from functools import wraps

from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.shortcuts import redirect

from accounts.decorators import privilegio_concedido, rol_efectivo


def permission_required_ui(perm):
    """Decorador de vista que exige un permiso nativo de Django.

    Uso: @permission_required_ui('purchases.approve_purchase')

    Los superusuarios y administradores del ERP (rol de la empresa
    activa) siempre tienen acceso, igual que en el resto de
    decoradores del proyecto.
    """

    def decorador(view_func):
        @wraps(view_func)
        def _wrapped(request, *args, **kwargs):
            if not request.user.is_authenticated:
                return redirect('accounts:login')
            usuario = request.user
            if (
                usuario.is_superuser
                or privilegio_concedido(request)
                or rol_efectivo(request) == usuario.Roles.ADMIN
                or usuario.has_perm(perm)
            ):
                return view_func(request, *args, **kwargs)
            messages.error(request, 'No tienes permisos para realizar esta acción.')
            raise PermissionDenied
        return _wrapped

    return decorador

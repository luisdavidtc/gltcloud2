"""
Decorador de seguridad del panel `/superadmin/`.

Requisito obligatorio de la Fase C: "El panel del Superadministrador
solo podrá ser utilizado por usuarios con `is_superuser=True` y
`empresa=None`. Ningún usuario administrador de una empresa podrá
acceder a este panel."

Es intencionalmente **más estricto** que `accounts.decorators.admin_required`
(que acepta cualquier `es_admin`, es decir también administradores de
una empresa puntual): aquí un administrador de empresa con
`is_superuser=False` NUNCA pasa, y tampoco pasa un usuario que por error
tenga `is_superuser=True` pero con una `empresa` asignada (por ejemplo,
un superusuario técnico usado para soporte dentro de una empresa
concreta) — la regla exige las dos condiciones a la vez, ver
`accounts.models.CustomUser.es_superadmin_plataforma`.
"""

from functools import wraps

from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import PermissionDenied
from django.shortcuts import redirect


def superadmin_required(view_func):
    """Restringe una vista a `request.user.es_superadmin_plataforma`."""

    @wraps(view_func)
    def _wrapped(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return redirect('accounts:login')
        if request.user.es_superadmin_plataforma:
            return view_func(request, *args, **kwargs)
        messages.error(request, 'Solo el Superadministrador de la plataforma puede acceder a esta sección.')
        raise PermissionDenied

    return _wrapped


class SuperadminRequiredMixin(LoginRequiredMixin):
    """Igual que `superadmin_required` pero para vistas basadas en clase."""

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return redirect('accounts:login')
        if request.user.es_superadmin_plataforma:
            return super().dispatch(request, *args, **kwargs)
        messages.error(request, 'Solo el Superadministrador de la plataforma puede acceder a esta sección.')
        raise PermissionDenied

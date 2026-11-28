"""
Control de acceso propio de `accounting`.

El proyecto ya tiene `accounts.decorators.role_required(*roles)` para
restringir vistas por rol, y en cualquier otro módulo nuevo se hubiera
reutilizado tal cual (ver `purchases/views.py`). Aquí se define un
decorador propio, `contabilidad_required`, en vez de usar
`role_required('admin', 'contador')` directamente, por un único motivo:
el requerimiento pide el mensaje exacto "No tiene permisos para
acceder al módulo." para Contabilidad, distinto del mensaje genérico
que ya usan todos los demás módulos del ERP
("No tienes permisos para acceder a esta sección."). Cambiar ese
mensaje en `accounts/decorators.py` afectaría a la vez a Ventas,
Inventario, Compras, etc. — exactamente lo que no se quiere tocar.
Por eso el mensaje distinto vive aislado en este único archivo, nuevo
y propio de `accounting`, con el mismo comportamiento (rol admin o
superusuario siempre pasan; si no, `messages.error` + `PermissionDenied`,
igual que el resto del ERP) para que Contabilidad se sienta un módulo
más y no un caso especial en su lógica.

Fase 2 del rediseño multiempresa: el rol se lee de la empresa activa
(`rol_efectivo(request)`, ver `accounts/decorators.py`), no de
`CustomUser.role` — este cambio es puramente sobre CUÁL rol se
consulta; la verificación de acceso seguro por token/OTP del módulo
(`security.decorators`, la pantalla de "Cerrar módulo de Contabilidad",
el 2FA por TOTP de la cuenta) no se toca en absoluto aquí.
"""

from functools import wraps

from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.shortcuts import redirect

from accounts.decorators import rol_efectivo

# Únicos roles que pueden ver y usar el módulo de Contabilidad, tal
# como pide el requerimiento (los superusuarios de plataforma también
# pasan, igual que en el resto del ERP).
ROLES_CONTABILIDAD = ('admin', 'contador')


def contabilidad_required(view_func):
    """Uso: @contabilidad_required sobre cualquier vista de `accounting`."""

    @wraps(view_func)
    def _wrapped(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return redirect('accounts:login')
        usuario = request.user
        if usuario.is_superuser or rol_efectivo(request) in ROLES_CONTABILIDAD:
            return view_func(request, *args, **kwargs)
        messages.error(request, 'No tiene permisos para acceder al módulo.')
        raise PermissionDenied
    return _wrapped

"""Aplica Roles y privilegios por URL (ver `security/privilegios.py`).

Va después de `EmpresaMiddleware` (necesita `request.empresa` y
`request.rol_en_empresa`). Para una URL que figura en el catálogo:

* privilegio concedido -> marca `request.privilegio_concedido = True`; los
  decoradores de `accounts.decorators` respetan esa marca, así un permiso
  que el Dueño otorgó a un rol funciona aunque la regla antigua del código
  no incluyera ese rol;
* privilegio denegado -> mensaje amigable y redirección (no página 403).

Una URL que no figura en el catálogo no cambia: sigue gobernada solo por
sus decoradores de siempre.
"""

from django.contrib import messages
from django.shortcuts import redirect

from .privilegios import PERMISOS_AUXILIARES, URL_A_PERMISO, tiene_permiso

MENSAJE_SIN_PERMISO = (
    'No tienes permiso para realizar esta acción. '
    'Si crees que deberías poder hacerlo, pide al Dueño que lo habilite en Roles y privilegios.'
)


def _redirigir_sin_permiso(request):
    """Vuelve a la página anterior o al inicio, con mensaje claro."""
    messages.error(request, MENSAJE_SIN_PERMISO)
    referer = request.META.get('HTTP_REFERER')
    if referer:
        return redirect(referer)
    return redirect('dashboard:index')


class PrivilegiosMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        request.privilegio_concedido = False
        return self.get_response(request)

    def process_view(self, request, view_func, view_args, view_kwargs):
        usuario = getattr(request, 'user', None)
        if usuario is None or not usuario.is_authenticated:
            return None
        match = getattr(request, 'resolver_match', None)
        # El POS permite entrar con una cuenta de salón solo a través de su
        # flujo validado por la vista. La vista comprueba el permiso individual,
        # la empresa, la caja y el bloqueo de la cuenta antes de mostrar o cobrar.
        if match and match.view_name == 'sales:sale_create' and (
            request.GET.get('cuenta_salon') or request.POST.get('cuenta_salon_id')
        ):
            return None
        codigo = URL_A_PERMISO.get(match.view_name) if match else None
        if codigo is None:
            return None
        if usuario.is_superuser:
            request.privilegio_concedido = True
            return None
        if getattr(request, 'empresa', None) is None:
            return None
        permisos = (codigo, *PERMISOS_AUXILIARES.get(match.view_name, ()))
        if any(tiene_permiso(request, permiso) for permiso in permisos):
            request.privilegio_concedido = True
            return None
        return _redirigir_sin_permiso(request)

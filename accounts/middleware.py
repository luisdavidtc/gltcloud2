"""
Middleware de la app `accounts`: fuerza el cambio de contraseña cuando
a un usuario se le asignó una contraseña temporal de 6 dígitos
(creación de empresa o reseteo desde el panel del Superadministrador,
ver `platform_admin/views.py`).

Mismo patrón que `tenants.middleware.EmpresaMiddleware` (una lista de
prefijos de URL siempre exentos, para no encerrar a nadie fuera de su
propio login/logout ni romper estáticos/medios): en vez de repetir la
comprobación en cada vista una por una, se revisa una sola vez por
request, apenas el usuario está autenticado.
"""

from django.shortcuts import redirect

# Igual que en `tenants.middleware.RUTAS_SIEMPRE_PERMITIDAS`: login,
# logout, la propia pantalla de cambio de contraseña y estáticos/medios
# no deben quedar atrapados por esta política (si no, nadie podría ni
# loguearse ni ver el formulario que se le está pidiendo).
RUTAS_SIEMPRE_PERMITIDAS = (
    '/cuentas/',
    '/registro/',
    '/privacidad/',
    '/terminos/',
    '/admin/',
    '/static/',
    '/media/',
)


class PasswordObligatorioMiddleware:
    """Si `request.user.debe_cambiar_password` es `True`, redirige a
    `accounts:cambiar_password_obligatorio` antes de dejar pasar la
    petición a cualquier otra vista del ERP."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user = getattr(request, 'user', None)
        if (
            user is not None
            and user.is_authenticated
            and user.debe_cambiar_password
            and not self._es_ruta_exenta(request.path)
        ):
            return redirect('accounts:cambiar_password_obligatorio')

        return self.get_response(request)

    @staticmethod
    def _es_ruta_exenta(path):
        return any(path.startswith(prefijo) for prefijo in RUTAS_SIEMPRE_PERMITIDAS)

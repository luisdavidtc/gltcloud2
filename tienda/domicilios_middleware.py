from django.conf import settings
from django.shortcuts import redirect


class AccesoDomiciliarioMiddleware:
    """Las credenciales de repartidor solo abren su portal y las rutas de sesión."""
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_view(self, request, view_func, view_args, view_kwargs):
        if not request.user.is_authenticated or request.user.role != 'domiciliario':
            return None
        if request.path.startswith(settings.STATIC_URL):
            return None
        permitidas = {
            'tienda:domiciliario_panel', 'tienda:domiciliario_servicio', 'tienda:domicilio_foto',
            'tienda:domiciliario_disponibilidad',
            'accounts:login', 'accounts:login_verificar', 'accounts:login_reenviar_codigo',
            'accounts:login_seleccionar_empresa', 'accounts:logout',
            'accounts:cambiar_password_obligatorio',
        }
        if request.resolver_match.view_name not in permitidas:
            return redirect('tienda:domiciliario_panel')
        return None

"""Detecta cambios de jornada antes de procesar cualquier vista del tenant."""
from .daily import expirar_sesiones


class DailyCashMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        empresa = getattr(request, 'empresa', None)
        if empresa is not None and getattr(request.user, 'is_authenticated', False):
            expirar_sesiones(empresa)
        return self.get_response(request)

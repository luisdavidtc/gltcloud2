from django.conf import settings
from django.http import HttpResponseNotFound


class DominioConsultaMiddleware:
    """Reserva el subdominio público para consulta y sus archivos estáticos."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.get_host().split(':', 1)[0].lower() == settings.CONSULTA_HOST:
            if request.path_info == '/':
                request.path_info = request.path = '/consulta/'
            elif request.path_info != '/consulta/' and not request.path_info.startswith('/' + settings.STATIC_URL.lstrip('/')):
                return HttpResponseNotFound()
        return self.get_response(request)

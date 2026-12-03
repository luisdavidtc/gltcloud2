"""Permite abrir módulos autorizados dentro de un marco del POS del mismo origen."""

from django.utils.cache import patch_vary_headers


class PestanasPOSMiddleware:
    namespaces = {'sales', 'purchases', 'inventory', 'accounting', 'nomina'}

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        respuesta = self.get_response(request)
        ruta = request.resolver_match
        if ruta and ruta.namespace in self.namespaces:
            patch_vary_headers(respuesta, ('Sec-Fetch-Dest', 'Sec-Fetch-Site'))
        if (
            request.headers.get('Sec-Fetch-Dest') == 'iframe'
            and request.headers.get('Sec-Fetch-Site') == 'same-origin'
            and getattr(request, 'user', None) is not None
            and request.user.is_authenticated
            and ruta and ruta.namespace in self.namespaces
            and respuesta.status_code < 400
            and 'X-Frame-Options' not in respuesta
        ):
            respuesta['X-Frame-Options'] = 'SAMEORIGIN'
        return respuesta

"""Endpoints JSON del POS: mismo servicio de Cotizaciones y empresa del middleware."""
import logging
from django.core.exceptions import PermissionDenied
from django.http import JsonResponse
from django.shortcuts import get_object_or_404
from django.views.decorators.http import require_GET, require_POST
from django.http import Http404
from clients.models import Client
from .access import exigir

logger = logging.getLogger(__name__)

@require_POST
def guardar(request):
    # CSRF se conserva: no se usa csrf_exempt. El adaptador valida módulo/permisos.
    from sales.pos_documentos import guardar_documento_pos
    try:
        return guardar_documento_pos(request)
    except Exception:
        logger.exception('Fallo en guardado POS Cotizaciones empresa=%s',
                         getattr(getattr(request, 'empresa', None), 'pk', None))
        return JsonResponse({'error': 'No se pudo confirmar el resultado del guardado. Revisa el historial antes de repetir para evitar duplicados.'}, status=500)

@require_GET
def cliente(request, pk):
    try:
        empresa = exigir(request, 'view_cotizacion')
        c = get_object_or_404(Client.objects.filter(disponibilidad__empresa=empresa,
                             disponibilidad__activo=True).distinct(), pk=pk)
        return JsonResponse({'id': c.pk, 'nombre': c.nombre_completo,
                             'email': (c.email or '').strip(),
                             'telefono': (c.celular or c.telefono or '').strip()})
    except PermissionDenied:
        return JsonResponse({'error': 'Cotizaciones desactivado o sin permiso de consulta.'}, status=403)
    except Http404:
        return JsonResponse({'error': 'El cliente no está disponible para la empresa activa.'}, status=404)

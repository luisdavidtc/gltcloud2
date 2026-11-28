"""Vista local para ensayar la interfaz sin persistir cobros."""
import re
from decimal import Decimal
from uuid import uuid4

from django.contrib.auth.decorators import login_required
from django.http import HttpResponseNotFound, JsonResponse
from django.urls import path
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from accounts.decorators import role_required
from company.utils import generar_qr_data_uri
from core.modulos import requiere_modulo
from erp_config.urls import urlpatterns as rutas_erp


def _es_local(request):
    return request.META.get('REMOTE_ADDR') in {'127.0.0.1', '::1'}


def contexto_demo(request):
    return {'pagos_glt_demo': _es_local(request)}


@login_required
@role_required('admin', 'vendedor')
@requiere_modulo('ventas')
@require_POST
@never_cache
def qr_demo(request):
    if not _es_local(request):
        return HttpResponseNotFound()
    valor = request.POST.get('monto', '')
    if not re.fullmatch(r'[0-9]{1,12}(?:[.][0-9]{1,2})?', valor) or Decimal(valor) <= 0:
        return JsonResponse({'error': 'Agrega productos con un total mayor a cero.'}, status=400)
    referencia = 'DEMO-' + uuid4().hex.upper()
    monto = format(Decimal(valor), '.2f')
    contenido = f'PAGOS GLT SIMULACION | {referencia} | COP {monto}'
    return JsonResponse({'referencia': referencia, 'qr': generar_qr_data_uri(contenido)})


urlpatterns = [path('pagos-glt/demo/qr/', qr_demo, name='pagos_glt_demo_qr'), *rutas_erp]

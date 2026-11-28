from django.db.models import Max

from tenants.models import Empresa
from .models import AjusteInventario, ConfiguracionInventario, TrasladoBodega


MAXIMO_CONSECUTIVO = 2_147_483_647
SERIES = {
    'ajuste': (AjusteInventario, 'piso_ajuste'),
    'traslado': (TrasladoBodega, 'piso_traslado'),
}


def bloquear_empresa(empresa):
    Empresa.objects.select_for_update().only('pk').get(pk=empresa.pk)


def siguiente_numero(empresa, serie):
    modelo, campo = SERIES[serie]
    piso = ConfiguracionInventario.objects.filter(empresa=empresa).values_list(campo, flat=True).first()
    emitido = modelo.objects.filter(empresa=empresa).aggregate(ultimo=Max('numero'))['ultimo']
    return max(piso or 1, (emitido or 0) + 1)


def asignar_numero(empresa, serie):
    bloquear_empresa(empresa)
    siguiente = siguiente_numero(empresa, serie)
    if siguiente > MAXIMO_CONSECUTIVO:
        raise ValueError('Se agotó el consecutivo de esta serie de inventario.')
    return siguiente

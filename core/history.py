"""
Auditoría de cambios para los modelos nuevos del ERP.

django-simple-history ya registra automáticamente, por cada cambio:
usuario, fecha/hora y el estado completo del registro (para poder ver
"qué cambió"). Lo único que no trae de fábrica es la dirección IP, así
que `AuditedHistoricalRecords` extiende `HistoricalRecords` para
agregar ese campo.

Uso en un modelo nuevo (Proveedor, Compra, Cotización, etc.), igual que
se usaría HistoricalRecords normal:

    from core.history import AuditedHistoricalRecords

    class Proveedor(models.Model):
        ...
        historial = AuditedHistoricalRecords()

No se aplica a los modelos ya existentes (Client, Product, Sale,
RepairOrder...) para no tocar su arquitectura actual.
"""

from django.db import models
from simple_history.middleware import HistoryRequestMiddleware  # noqa: F401  (registra el middleware)
from simple_history.models import HistoricalRecords
from simple_history.signals import pre_create_historical_record


class AuditedHistoricalRecords(HistoricalRecords):
    """HistoricalRecords + campo `ip_address` en la tabla de historial."""

    def get_extra_fields(self, model, fields):
        extra_fields = super().get_extra_fields(model, fields)
        extra_fields['ip_address'] = models.GenericIPAddressField(
            'Dirección IP', null=True, blank=True,
        )
        return extra_fields


def _obtener_ip_cliente(request):
    """IP real del cliente, considerando que el servidor esté detrás de
    un proxy/balanceador (caso común en despliegues con Nginx)."""
    reenviada = request.META.get('HTTP_X_FORWARDED_FOR')
    if reenviada:
        return reenviada.split(',')[0].strip()
    return request.META.get('REMOTE_ADDR')


def _asignar_ip_en_historial(sender, history_instance, **kwargs):
    """Receptor de la señal `pre_create_historical_record` de simple_history.

    Si el modelo usa AuditedHistoricalRecords (tiene el campo `ip_address`)
    y hay una request activa -guardada por `HistoryRequestMiddleware`-,
    se guarda la IP en el registro histórico que se está creando.
    """
    if not hasattr(history_instance, 'ip_address'):
        return
    request = getattr(HistoricalRecords.context, 'request', None)
    if request is not None:
        history_instance.ip_address = _obtener_ip_cliente(request)


pre_create_historical_record.connect(_asignar_ip_en_historial)

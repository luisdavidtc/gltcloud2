import uuid

from django.db import models
from django.db.models import Q


class ConfiguracionRecaudo(models.Model):
    empresa = models.OneToOneField('tenants.Empresa', on_delete=models.PROTECT)
    proveedor = models.SlugField(max_length=40)
    comercio = models.CharField(max_length=120)
    habilitado_sandbox = models.BooleanField(default=False)


class Cobro(models.Model):
    class Estado(models.TextChoices):
        NUEVO = 'nuevo', 'Nuevo'
        PENDIENTE = 'pendiente', 'Pendiente'
        RECAUDADO = 'recaudado', 'Recaudado'
        VENCIDO = 'vencido', 'Vencido'
        CANCELADO = 'cancelado', 'Cancelado'
        REVISION = 'revision', 'En revisión'

    venta = models.ForeignKey('sales.Sale', on_delete=models.PROTECT, related_name='cobros_glt')
    configuracion = models.ForeignKey(ConfiguracionRecaudo, on_delete=models.PROTECT)
    proveedor = models.SlugField(max_length=40)
    comercio = models.CharField(max_length=120)
    referencia = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    monto = models.DecimalField(max_digits=14, decimal_places=2)
    moneda = models.CharField(max_length=3, default='COP')
    estado = models.CharField(max_length=12, choices=Estado.choices, default=Estado.NUEVO)
    referencia_proveedor = models.CharField(max_length=180, blank=True)
    transaccion_proveedor = models.CharField(max_length=180, blank=True)
    contenido_qr = models.TextField(blank=True)
    vence_en = models.DateTimeField()
    creado_en = models.DateTimeField(auto_now_add=True)
    confirmado_en = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['venta'], condition=Q(estado__in=['nuevo', 'pendiente', 'recaudado', 'revision']),
                                    name='glt_un_cobro_abierto_por_venta'),
            models.UniqueConstraint(fields=['proveedor', 'comercio', 'transaccion_proveedor'],
                                    condition=~Q(transaccion_proveedor=''), name='glt_transaccion_proveedor_unica'),
            models.CheckConstraint(condition=Q(monto__gt=0), name='glt_monto_positivo'),
        ]


class EventoCobro(models.Model):
    cobro = models.ForeignKey(Cobro, on_delete=models.PROTECT, related_name='eventos')
    id_externo = models.CharField(max_length=180)
    transaccion = models.CharField(max_length=180)
    monto = models.DecimalField(max_digits=14, decimal_places=2)
    moneda = models.CharField(max_length=3)
    resultado = models.CharField(max_length=30)
    recibido_en = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['cobro', 'id_externo'], name='glt_evento_unico_por_cobro'),
        ]

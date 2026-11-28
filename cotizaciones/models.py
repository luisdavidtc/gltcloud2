from decimal import Decimal
from django.conf import settings
from django.core.validators import MinValueValidator, MaxValueValidator
from django.db import models
from simple_history.models import HistoricalRecords

class ConsecutivoCotizacion(models.Model):
    empresa = models.OneToOneField('tenants.Empresa', on_delete=models.PROTECT)
    ultimo = models.PositiveBigIntegerField(default=0)

class Cotizacion(models.Model):
    class Estado(models.TextChoices):
        PENDIENTE = 'pendiente', 'Pendiente'
        APROBADA = 'aprobada', 'Aprobada'
        RECHAZADA = 'rechazada', 'Rechazada'
        CONVERTIDA = 'convertida', 'Convertida a venta'
    empresa = models.ForeignKey('tenants.Empresa', on_delete=models.PROTECT, related_name='cotizaciones')
    numero = models.PositiveBigIntegerField(editable=False)
    fecha_creacion = models.DateTimeField(auto_now_add=True)
    fecha_validez = models.DateField()
    cliente = models.ForeignKey('clients.Client', on_delete=models.PROTECT)
    vendedor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    subtotal = models.DecimalField(max_digits=14, decimal_places=2, default=0, editable=False)
    descuento_porcentaje = models.DecimalField(max_digits=5, decimal_places=2, default=0,
        validators=[MinValueValidator(0), MaxValueValidator(100)])
    descuento = models.DecimalField(max_digits=14, decimal_places=2, default=0, editable=False)
    iva = models.DecimalField(max_digits=14, decimal_places=2, default=0, editable=False)
    total = models.DecimalField(max_digits=14, decimal_places=2, default=0, editable=False)
    estado = models.CharField(max_length=12, choices=Estado.choices, default=Estado.PENDIENTE)
    venta = models.OneToOneField('sales.Sale', on_delete=models.PROTECT, null=True, blank=True, related_name='cotizacion_origen')
    observaciones = models.TextField(blank=True)
    history = HistoricalRecords()
    class Meta:
        ordering = ['-fecha_creacion', '-pk']
        constraints = [
            models.UniqueConstraint(fields=['empresa', 'numero'], name='cotizacion_empresa_numero_uniq'),
            models.CheckConstraint(condition=models.Q(descuento_porcentaje__gte=0, descuento_porcentaje__lte=100), name='cotizacion_descuento_rango'),
            models.CheckConstraint(condition=(models.Q(estado='convertida', venta__isnull=False) | (~models.Q(estado='convertida') & models.Q(venta__isnull=True))), name='cotizacion_estado_venta_coherente'),
        ]
        permissions = [('convertir_cotizacion', 'Puede convertir una cotización a venta'),
                       ('enviar_cotizacion', 'Puede enviar una cotización por correo'),
                       ('aprobar_cotizacion', 'Puede aprobar o rechazar una cotización')]
    @property
    def codigo(self): return f'COT-{self.numero:06d}'
    @property
    def base_imponible(self): return self.total - self.iva
    def __str__(self): return self.codigo

class DetalleCotizacion(models.Model):
    cotizacion = models.ForeignKey(Cotizacion, on_delete=models.CASCADE, related_name='detalles')
    producto = models.ForeignKey('inventory.Product', on_delete=models.PROTECT)
    descripcion = models.CharField(max_length=200)  # Copia histórica, no nombre mutable.
    cantidad = models.PositiveIntegerField(validators=[MinValueValidator(1)])
    precio_unitario = models.DecimalField(max_digits=12, decimal_places=2, validators=[MinValueValidator(0)])
    iva_porcentaje = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal('19'), validators=[MinValueValidator(0)])
    subtotal = models.DecimalField(max_digits=14, decimal_places=2, editable=False)
    history = HistoricalRecords()
    class Meta:
        constraints = [models.CheckConstraint(condition=models.Q(cantidad__gt=0), name='cotizacion_detalle_cantidad_positiva'),
            models.CheckConstraint(condition=models.Q(precio_unitario__gte=0), name='cotizacion_detalle_precio_no_negativo')]

class EnvioCotizacion(models.Model):
    cotizacion = models.ForeignKey(Cotizacion, on_delete=models.PROTECT, related_name='envios')
    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    destinatario = models.EmailField()
    fecha = models.DateTimeField(auto_now_add=True)
    enviado = models.BooleanField(default=False)
    error = models.CharField(max_length=150, blank=True)

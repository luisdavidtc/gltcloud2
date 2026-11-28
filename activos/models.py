from decimal import Decimal

from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import Q

from core.history import AuditedHistoricalRecords


class Metodo(models.TextChoices):
    LINEAL = 'lineal', 'Línea recta'
    SUMA_DIGITOS = 'suma_digitos', 'Suma de dígitos de los años'
    NO_DEPRECIABLE = 'no_depreciable', 'No depreciable'


class Categoria(models.Model):
    empresa = models.ForeignKey('tenants.Empresa', on_delete=models.PROTECT)
    codigo = models.SlugField(max_length=35)
    nombre = models.CharField(max_length=120)
    vida_meses = models.PositiveSmallIntegerField('Vida útil en meses', validators=[MinValueValidator(1)])
    metodo = models.CharField(max_length=20, choices=Metodo.choices, default=Metodo.LINEAL)
    porcentaje_residual = models.DecimalField('Valor residual (%)', max_digits=5, decimal_places=2, default=0)
    contabilizar_automaticamente = models.BooleanField(
        'Contabilizar automáticamente en el cierre mensual', default=False,
        help_text='Aplica al proceso programado. Desactiva esta opción para revisar y aprobar cada propuesta.',
    )
    cuenta_activo = models.ForeignKey('accounting.CuentaContable', on_delete=models.PROTECT, related_name='+')
    cuenta_acumulada = models.ForeignKey('accounting.CuentaContable', on_delete=models.PROTECT, related_name='+')
    cuenta_depreciacion = models.ForeignKey('accounting.CuentaContable', on_delete=models.PROTECT, related_name='+')
    cuenta_apertura = models.ForeignKey('accounting.CuentaContable', on_delete=models.PROTECT, related_name='+')
    cuenta_baja = models.ForeignKey('accounting.CuentaContable', on_delete=models.PROTECT, related_name='+')
    historial = AuditedHistoricalRecords()

    class Meta:
        ordering = ['nombre']
        constraints = [models.UniqueConstraint(fields=['empresa', 'codigo'], name='categoria_activo_codigo_empresa')]

    def __str__(self):
        return f'{self.codigo} · {self.nombre}'


class Activo(models.Model):
    empresa = models.ForeignKey('tenants.Empresa', on_delete=models.PROTECT)
    categoria = models.ForeignKey(Categoria, on_delete=models.PROTECT)
    compra_origen = models.OneToOneField('purchases.ActivoFijoCompra', on_delete=models.PROTECT, null=True, blank=True)
    codigo = models.CharField(max_length=80)
    nombre = models.CharField(max_length=180)
    serie = models.CharField(max_length=100, blank=True)
    ubicacion = models.CharField(max_length=150, blank=True)
    responsable = models.ForeignKey(settings.AUTH_USER_MODEL, related_name='+', on_delete=models.PROTECT, null=True, blank=True)
    fecha_adquisicion = models.DateField()
    fecha_inicio = models.DateField('Fecha inicial en el ERP')
    costo = models.DecimalField(max_digits=14, decimal_places=2)
    residual = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    vida_meses = models.PositiveSmallIntegerField()
    metodo = models.CharField(max_length=20, choices=Metodo.choices)
    acumulada_inicial = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    fecha_baja = models.DateField(null=True, blank=True)
    compra_anulada = models.BooleanField(default=False)
    registrado_por = models.ForeignKey(settings.AUTH_USER_MODEL, related_name='+', on_delete=models.PROTECT)
    historial = AuditedHistoricalRecords()

    class Meta:
        ordering = ['codigo', 'pk']
        constraints = [
            models.UniqueConstraint(fields=['empresa', 'codigo'], name='activo_codigo_empresa'),
            models.UniqueConstraint(fields=['empresa', 'serie'], condition=~Q(serie=''), name='activo_serie_empresa'),
        ]

    def __str__(self):
        return f'{self.codigo} · {self.nombre}'

    @property
    def depreciacion_acumulada(self):
        return self.acumulada_inicial + sum((d.importe for d in self.depreciaciones.all() if d.asiento_id), Decimal('0'))

    @property
    def valor_libros(self):
        if self.fecha_baja or self.compra_anulada:
            return Decimal('0')
        return self.costo - self.depreciacion_acumulada

    @property
    def totalmente_depreciado(self):
        return self.metodo != Metodo.NO_DEPRECIABLE and self.depreciacion_acumulada >= self.costo - self.residual


class Depreciacion(models.Model):
    activo = models.ForeignKey(Activo, on_delete=models.PROTECT, related_name='depreciaciones')
    fecha = models.DateField()
    importe = models.DecimalField(max_digits=14, decimal_places=2)
    asiento = models.OneToOneField('accounting.AsientoContable', on_delete=models.PROTECT, null=True, blank=True)
    aprobada_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True)
    creada_en = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-fecha']
        constraints = [models.UniqueConstraint(fields=['activo', 'fecha'], name='depreciacion_activo_fecha')]


class Evento(models.Model):
    class Tipo(models.TextChoices):
        MANTENIMIENTO = 'mantenimiento', 'Mantenimiento'
        TRASLADO = 'traslado', 'Traslado / cambio de responsable'
        BAJA = 'baja', 'Baja'
        ANULACION = 'anulacion', 'Anulación de compra'

    activo = models.ForeignKey(Activo, on_delete=models.PROTECT, related_name='eventos')
    tipo = models.CharField(max_length=20, choices=Tipo.choices)
    fecha = models.DateField()
    detalle = models.TextField()
    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    asiento = models.OneToOneField('accounting.AsientoContable', on_delete=models.PROTECT, null=True, blank=True)
    registrado_en = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-fecha', '-pk']

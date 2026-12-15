"""Registros comerciales que complementan la suscripción existente."""

from datetime import timedelta
from uuid import uuid4

from django.conf import settings
from django.db import models
from django.utils import timezone


class Licencia(models.Model):
    class Tipo(models.TextChoices):
        PRUEBA = 'prueba', 'Prueba'
        MENSUAL = 'mensual', 'Mensual'
        ANUAL = 'anual', 'Anual'
        PERPETUA = 'perpetua', 'Perpetua'

    class Estado(models.TextChoices):
        PENDIENTE = 'pendiente', 'Pendiente de activación'
        ACTIVA = 'activa', 'Activa'
        PRUEBA = 'prueba', 'En prueba'
        GRACIA = 'gracia', 'En gracia'
        VENCIDA = 'vencida', 'Vencida'
        SUSPENDIDA = 'suspendida', 'Suspendida'
        REVOCADA = 'revocada', 'Revocada'

    identificador = models.UUIDField(default=uuid4, unique=True, editable=False)
    empresa = models.OneToOneField('tenants.Empresa', on_delete=models.PROTECT, related_name='licencia_saas')
    tipo = models.CharField(max_length=10, choices=Tipo.choices)
    estado = models.CharField(max_length=10, choices=Estado.choices, default=Estado.PENDIENTE)
    emitida = models.DateTimeField(auto_now_add=True)
    activada = models.DateTimeField(null=True)
    vence = models.DateTimeField(null=True)
    dias_gracia = models.PositiveSmallIntegerField(default=0)
    condiciones = models.TextField(blank=True)

    @property
    def fecha_limite(self):
        return self.vence + timedelta(days=self.dias_gracia) if self.vence else None

    @property
    def estado_actual(self):
        if self.estado != self.Estado.ACTIVA:
            return self.estado
        ahora = timezone.now()
        if self.vence and ahora >= self.vence:
            return self.Estado.GRACIA if ahora < self.fecha_limite else self.Estado.VENCIDA
        if self.tipo == self.Tipo.PRUEBA:
            return self.Estado.PRUEBA
        return self.Estado.ACTIVA

    @property
    def solo_lectura(self):
        return self.estado_actual in (self.Estado.VENCIDA, self.Estado.SUSPENDIDA, self.Estado.REVOCADA, self.Estado.PENDIENTE)

    @property
    def etiqueta_actual(self):
        return self.Estado(self.estado_actual).label

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=(models.Q(tipo='perpetua', vence__isnull=True) | (~models.Q(tipo='perpetua') & models.Q(vence__isnull=False))),
                name='saas_licencia_vencimiento_por_tipo',
            ),
        ]


class SolicitudServicio(models.Model):
    class Tipo(models.TextChoices):
        PLAN = 'plan', 'Cambio de plan'
        USUARIOS = 'usuarios', 'Ampliar usuarios'
        SUCURSALES = 'sucursales', 'Ampliar sucursales'
        ALMACENAMIENTO = 'almacenamiento', 'Ampliar almacenamiento'
        MODULOS = 'modulos', 'Contratar módulos'
        RENOVACION = 'renovacion', 'Renovar suscripción'
        SERVICIO = 'servicio', 'Servicio adicional / soporte'

    class Estado(models.TextChoices):
        PENDIENTE = 'pendiente', 'Pendiente'
        REVISION = 'revision', 'En revisión'
        ATENDIDA = 'atendida', 'Atendida'
        RECHAZADA = 'rechazada', 'Rechazada'

    empresa = models.ForeignKey('tenants.Empresa', on_delete=models.PROTECT)
    solicitante = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
    tipo = models.CharField(max_length=16, choices=Tipo.choices)
    detalle = models.TextField(max_length=1500)
    estado = models.CharField(max_length=12, choices=Estado.choices, default=Estado.PENDIENTE)
    respuesta = models.TextField(max_length=1500, blank=True)
    creada = models.DateTimeField(auto_now_add=True)
    actualizada = models.DateTimeField(auto_now=True)

    class Meta:
        indexes = [models.Index(fields=['empresa', '-creada']), models.Index(fields=['estado', '-creada'])]


class CredencialAPI(models.Model):
    empresa = models.ForeignKey('tenants.Empresa', on_delete=models.PROTECT)
    selector = models.CharField(max_length=32, unique=True, editable=False)
    huella = models.CharField(max_length=64, editable=False)
    nombre = models.CharField(max_length=80)
    permite_stock = models.BooleanField(default=False)
    vence = models.DateTimeField()
    creada = models.DateTimeField(auto_now_add=True)
    revocada = models.DateTimeField(null=True)
    ultimo_uso = models.DateTimeField(null=True)


class ConsumoAPI(models.Model):
    empresa = models.ForeignKey('tenants.Empresa', on_delete=models.PROTECT)
    fecha = models.DateField()
    admitidas = models.PositiveIntegerField(default=0)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=('empresa', 'fecha'), name='saas_api_consumo_empresa_dia'),
        ]


class PagoSuscripcion(models.Model):
    class Medio(models.TextChoices):
        TRANSFERENCIA = 'transferencia', 'Transferencia bancaria'
        CONSIGNACION = 'consignacion', 'Consignación'

    class Estado(models.TextChoices):
        PENDIENTE = 'pendiente', 'Pendiente'
        APROBADO = 'aprobado', 'Aprobado'
        RECHAZADO = 'rechazado', 'Rechazado'

    empresa = models.ForeignKey('tenants.Empresa', on_delete=models.PROTECT)
    suscripcion = models.ForeignKey('tenants.Suscripcion', on_delete=models.PROTECT)
    registrado_por = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name='+')
    revisado_por = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name='+')
    medio = models.CharField(max_length=14, choices=Medio.choices)
    referencia = models.CharField(max_length=80)
    valor_cop = models.DecimalField(max_digits=14, decimal_places=2)
    comprobante = models.BinaryField(editable=False)
    tipo_comprobante = models.CharField(max_length=10)
    estado = models.CharField(max_length=10, choices=Estado.choices, default=Estado.PENDIENTE)
    observacion = models.CharField(max_length=300, blank=True)
    creado = models.DateTimeField(auto_now_add=True)
    revisado = models.DateTimeField(null=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=('empresa', 'medio', 'referencia'), name='saas_pago_referencia_unica'),
            models.CheckConstraint(condition=models.Q(valor_cop__gt=0), name='saas_pago_valor_positivo'),
        ]

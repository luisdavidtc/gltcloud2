import uuid

from django.conf import settings
from django.db import models
from django.db.models import Q


class ConfiguracionDomicilios(models.Model):
    empresa = models.OneToOneField('tenants.Empresa', on_delete=models.CASCADE)
    activo = models.BooleanField(default=False)
    ciudad = models.CharField(max_length=100)
    direccion = models.CharField('Dirección de recogida', max_length=200)
    latitud = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    longitud = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    mapa = models.CharField(max_length=12, choices=[('osm', 'OpenStreetMap')], default='osm')
    radio_maximo_km = models.DecimalField(
        'Distancia máxima desde el local (km)', max_digits=6, decimal_places=2, default=30,
        help_text='Se aplica a las zonas sin límites ni radio propios.',
    )
    correo = models.BooleanField('Notificar por correo', default=False)
    whatsapp = models.BooleanField('Notificar por WhatsApp', default=False)
    condiciones = models.TextField(blank=True)
    exigir_pin_entrega = models.BooleanField(
        'Solicitar código de entrega a nuevos servicios', default=False,
    )


class ZonaDomicilio(models.Model):
    configuracion = models.ForeignKey(ConfiguracionDomicilios, on_delete=models.CASCADE, related_name='zonas')
    ciudad = models.CharField(max_length=100)
    barrio = models.CharField(max_length=100, blank=True, help_text='Vacío para cubrir toda la ciudad.')
    clave_ciudad = models.CharField(max_length=100, editable=False)
    clave_barrio = models.CharField(max_length=100, editable=False)
    tarifa = models.DecimalField('Tarifa operativa', max_digits=12, decimal_places=2, default=0)
    activa = models.BooleanField(default=True)
    geometria = models.JSONField('Límites (GeoJSON)', null=True, blank=True)
    latitud = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    longitud = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    radio_km = models.DecimalField('Radio de cobertura (km)', max_digits=6, decimal_places=2, null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['configuracion', 'clave_ciudad', 'clave_barrio'], name='tienda_zona_domicilio_unica'),
            models.CheckConstraint(condition=Q(tarifa__gte=0), name='tienda_zona_tarifa_positiva'),
            models.CheckConstraint(condition=Q(radio_km__isnull=True) | Q(radio_km__gt=0), name='tienda_zona_radio_positivo'),
        ]


class Domiciliario(models.Model):
    empresa = models.ForeignKey('tenants.Empresa', on_delete=models.PROTECT)
    usuario = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    activo = models.BooleanField(default=True)
    disponible = models.BooleanField(default=True)

    def __str__(self):
        return self.usuario.get_full_name() or self.usuario.get_username()


class ServicioDomicilio(models.Model):
    class Estado(models.TextChoices):
        ASIGNADO = 'asignado', 'Asignado'
        ACEPTADO = 'aceptado', 'Aceptado'
        HACIA_TIENDA = 'hacia_tienda', 'Camino al establecimiento'
        RECOGIDO = 'recogido', 'Pedido recogido'
        HACIA_CLIENTE = 'hacia_cliente', 'Camino al cliente'
        ENTREGADO = 'entregado', 'Entregado'
        INCIDENCIA = 'incidencia', 'Incidencia'
        RECHAZADO = 'rechazado', 'Rechazado'
        CANCELADO = 'cancelado', 'Cancelado'
        REASIGNADO = 'reasignado', 'Reasignado'

    token = models.UUIDField(default=uuid.uuid4, editable=False, unique=True)
    pedido = models.ForeignKey('tienda.PedidoOnline', on_delete=models.PROTECT, related_name='domicilios')
    domiciliario = models.ForeignKey(Domiciliario, on_delete=models.PROTECT, related_name='servicios')
    estado = models.CharField(max_length=16, choices=Estado.choices, default=Estado.ASIGNADO)
    abierto = models.BooleanField(default=True)
    recogido = models.BooleanField(default=False)
    origen = models.CharField(max_length=200)
    destino = models.CharField(max_length=420)
    tarifa = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    creado = models.DateTimeField(auto_now_add=True)
    cerrado = models.DateTimeField(null=True, blank=True)
    pin_cifrado = models.CharField(max_length=128, default='', blank=True, editable=False)
    pin_intentos = models.PositiveSmallIntegerField(default=0, editable=False)

    class Meta:
        ordering = ['-creado', '-pk']
        constraints = [
            models.UniqueConstraint(fields=['pedido'], condition=Q(abierto=True), name='tienda_domicilio_pedido_abierto'),
            models.UniqueConstraint(fields=['domiciliario'], condition=Q(abierto=True), name='tienda_domiciliario_ocupado'),
        ]


class EventoDomicilio(models.Model):
    servicio = models.ForeignKey(ServicioDomicilio, on_delete=models.PROTECT, related_name='eventos')
    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    estado = models.CharField(max_length=16, choices=ServicioDomicilio.Estado.choices)
    nota = models.TextField(blank=True)
    latitud = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    longitud = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    foto = models.BinaryField(null=True, editable=False)
    creado = models.DateTimeField(auto_now_add=True)


class NotificacionDomicilio(models.Model):
    class Destinatario(models.TextChoices):
        REPARTIDOR = 'repartidor', 'Domiciliario'
        DESPACHADOR = 'despachador', 'Administración'
        CLIENTE = 'cliente', 'Cliente'

    evento = models.ForeignKey(EventoDomicilio, on_delete=models.PROTECT, related_name='notificaciones')
    destinatario = models.CharField(max_length=12, choices=Destinatario.choices, default=Destinatario.REPARTIDOR)
    canal = models.CharField(max_length=10, choices=[('correo', 'Correo'), ('whatsapp', 'WhatsApp')])
    destino = models.CharField(max_length=254)
    enlace = models.URLField(max_length=500)
    intentos = models.PositiveSmallIntegerField(default=0)
    disponible_desde = models.DateTimeField(db_index=True)
    enviada = models.DateTimeField(null=True, blank=True)
    error = models.CharField(max_length=300, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['evento', 'canal', 'destino'], name='tienda_aviso_domicilio_destino_unico'),
        ]



class OperacionDomicilio(models.Model):
    empresa = models.ForeignKey('tenants.Empresa', on_delete=models.PROTECT)
    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    accion = models.CharField(max_length=40)
    objeto_id = models.PositiveBigIntegerField()
    nota = models.TextField(default='', blank=True)
    creado = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-creado', '-pk']

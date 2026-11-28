"""Modelos simplificados de Domicilios GLT.

Diseño:
- Varias direcciones de recogida por empresa.
- Cobertura = radio en km desde la dirección de recogida elegida.
- Domiciliario con correo y WhatsApp para avisos.
- Servicio con link, info de pago (contraentrega / ya pagado),
  valor a recaudar, lo que recibe el domiciliario, PIN de 4 dígitos
  y evidencia de entrega (foto).
"""
import uuid

from django.conf import settings
from django.db import models
from django.db.models import Q


class ConfiguracionDomicilios(models.Model):
    """Configuración general de domicilios por empresa."""

    empresa = models.OneToOneField('tenants.Empresa', on_delete=models.CASCADE)
    activo = models.BooleanField(default=False)

    # Cobertura simple: radio en km desde la dirección de recogida
    radio_km = models.DecimalField(
        'Radio de cobertura (km)',
        max_digits=6,
        decimal_places=2,
        default=8,
        help_text='Distancia máxima desde la dirección de recogida. Si el cliente está más lejos, no se permite el envío.',
    )

    # Notificaciones
    correo = models.BooleanField('Notificar por correo', default=True)
    whatsapp = models.BooleanField('Notificar por WhatsApp', default=True)

    # Texto libre que ve el cliente en el checkout
    condiciones = models.TextField('Condiciones de domicilio', blank=True)

    # PIN de 4 dígitos en la entrega
    exigir_pin_entrega = models.BooleanField(
        'Solicitar código de entrega',
        default=True,
        help_text='Si está activo, se genera un código de 4 dígitos por cada servicio.',
    )

    class Meta:
        verbose_name = 'Configuración de domicilios'
        verbose_name_plural = 'Configuraciones de domicilios'

    def __str__(self):
        return f'Domicilios · {self.empresa}'


class DireccionRecogida(models.Model):
    """Puntos de donde sale el domiciliario (pueden ser varios)."""

    configuracion = models.ForeignKey(
        ConfiguracionDomicilios,
        on_delete=models.CASCADE,
        related_name='direcciones',
    )
    nombre = models.CharField(
        'Nombre',
        max_length=100,
        help_text='Ej: Local principal, Bodega norte',
    )
    ciudad = models.CharField(max_length=100)
    direccion = models.CharField('Dirección', max_length=200)
    latitud = models.DecimalField(max_digits=9, decimal_places=6)
    longitud = models.DecimalField(max_digits=9, decimal_places=6)
    activa = models.BooleanField(default=True)
    es_principal = models.BooleanField(
        'Principal',
        default=False,
        help_text='Se usa por defecto al asignar un domicilio.',
    )
    orden = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ['orden', 'pk']
        verbose_name = 'Dirección de recogida'
        verbose_name_plural = 'Direcciones de recogida'
        constraints = [
            models.UniqueConstraint(
                fields=['configuracion'],
                condition=Q(es_principal=True),
                name='tienda_una_direccion_principal',
            ),
        ]

    def __str__(self):
        return f'{self.nombre} · {self.ciudad}'


class Domiciliario(models.Model):
    """Persona que realiza las entregas."""

    empresa = models.ForeignKey('tenants.Empresa', on_delete=models.PROTECT)
    usuario = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name='perfil_domiciliario',
    )
    # Contacto para avisos (pueden diferir del usuario)
    correo = models.EmailField('Correo para avisos', blank=True)
    whatsapp = models.CharField(
        'WhatsApp',
        max_length=30,
        blank=True,
        help_text='Número con indicativo país, ej: 573001234567',
    )
    activo = models.BooleanField(default=True)
    disponible = models.BooleanField(
        default=True,
        help_text='Si está apagado, no recibe nuevas asignaciones.',
    )

    class Meta:
        verbose_name = 'Domiciliario'
        verbose_name_plural = 'Domiciliarios'

    def __str__(self):
        return self.usuario.get_full_name() or self.usuario.get_username()

    def correo_aviso(self):
        return self.correo or getattr(self.usuario, 'email', '') or ''

    def whatsapp_aviso(self):
        return self.whatsapp or ''


class ServicioDomicilio(models.Model):
    """Un servicio de domicilio asociado a un pedido online."""

    class Estado(models.TextChoices):
        ASIGNADO = 'asignado', 'Asignado'          # Esperando que el domiciliario acepte
        ACEPTADO = 'aceptado', 'Aceptado'          # Aceptó, va a recoger
        RECOGIDO = 'recogido', 'Recogido'          # Ya tiene el pedido
        EN_CAMINO = 'en_camino', 'En camino'       # Va hacia el cliente
        ENTREGADO = 'entregado', 'Entregado'
        RECHAZADO = 'rechazado', 'Rechazado'
        CANCELADO = 'cancelado', 'Cancelado'

    class EstadoPagoCliente(models.TextChoices):
        YA_PAGADO = 'ya_pagado', 'Ya pagado'
        CONTRAENTREGA = 'contraentrega', 'Contraentrega'

    token = models.UUIDField(default=uuid.uuid4, editable=False, unique=True)

    pedido = models.ForeignKey(
        'tienda.PedidoOnline',
        on_delete=models.PROTECT,
        related_name='domicilios',
    )
    domiciliario = models.ForeignKey(
        Domiciliario,
        on_delete=models.PROTECT,
        related_name='servicios',
    )
    direccion_recogida = models.ForeignKey(
        DireccionRecogida,
        on_delete=models.PROTECT,
        related_name='servicios',
    )

    estado = models.CharField(
        max_length=16,
        choices=Estado.choices,
        default=Estado.ASIGNADO,
    )
    abierto = models.BooleanField(default=True)

    # --- Info clara para el domiciliario ---
    estado_pago_cliente = models.CharField(
        'Estado del pago del cliente',
        max_length=16,
        choices=EstadoPagoCliente.choices,
        default=EstadoPagoCliente.CONTRAENTREGA,
    )
    valor_recaudar = models.DecimalField(
        'Valor a recaudar del cliente',
        max_digits=12,
        decimal_places=2,
        default=0,
        help_text='0 si ya pagó. Si es contraentrega, el total del pedido.',
    )
    pago_domiciliario = models.DecimalField(
        'Lo que recibe el domiciliario',
        max_digits=12,
        decimal_places=2,
        default=0,
        help_text='Monto que se le paga al domiciliario por este servicio.',
    )

    # Direcciones (texto para mostrar y para Waze/Maps)
    origen_texto = models.CharField('Dirección de recogida', max_length=250)
    destino_texto = models.CharField('Dirección del cliente', max_length=420)
    destino_latitud = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    destino_longitud = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)

    # PIN de 4 dígitos (se guarda cifrado)
    pin_cifrado = models.CharField(max_length=128, default='', blank=True, editable=False)
    pin_intentos = models.PositiveSmallIntegerField(default=0, editable=False)

    creado = models.DateTimeField(auto_now_add=True)
    cerrado = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-creado', '-pk']
        verbose_name = 'Servicio de domicilio'
        verbose_name_plural = 'Servicios de domicilio'
        constraints = [
            models.UniqueConstraint(
                fields=['pedido'],
                condition=Q(abierto=True),
                name='tienda_domicilio_pedido_abierto',
            ),
            models.UniqueConstraint(
                fields=['domiciliario'],
                condition=Q(abierto=True),
                name='tienda_domiciliario_ocupado',
            ),
            models.CheckConstraint(
                condition=Q(valor_recaudar__gte=0),
                name='tienda_servicio_valor_recaudar_positivo',
            ),
            models.CheckConstraint(
                condition=Q(pago_domiciliario__gte=0),
                name='tienda_servicio_pago_domiciliario_positivo',
            ),
        ]

    def __str__(self):
        return f'Servicio {self.pk} · Pedido #{self.pedido_id} · {self.get_estado_display()}'


class EventoDomicilio(models.Model):
    """Historial de cambios de estado y evidencias (foto de entrega)."""

    servicio = models.ForeignKey(
        ServicioDomicilio,
        on_delete=models.PROTECT,
        related_name='eventos',
    )
    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    estado = models.CharField(max_length=16, choices=ServicioDomicilio.Estado.choices)
    nota = models.TextField(blank=True)
    latitud = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    longitud = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    foto = models.BinaryField(null=True, editable=False)
    creado = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['creado', 'pk']
        verbose_name = 'Evento de domicilio'
        verbose_name_plural = 'Eventos de domicilio'


class NotificacionDomicilio(models.Model):
    """Avisos por correo o WhatsApp (principalmente al domiciliario)."""

    class Destinatario(models.TextChoices):
        REPARTIDOR = 'repartidor', 'Domiciliario'
        DESPACHADOR = 'despachador', 'Administración'
        CLIENTE = 'cliente', 'Cliente'

    evento = models.ForeignKey(
        EventoDomicilio,
        on_delete=models.PROTECT,
        related_name='notificaciones',
    )
    destinatario = models.CharField(
        max_length=12,
        choices=Destinatario.choices,
        default=Destinatario.REPARTIDOR,
    )
    canal = models.CharField(
        max_length=10,
        choices=[('correo', 'Correo'), ('whatsapp', 'WhatsApp')],
    )
    destino = models.CharField(max_length=254)
    enlace = models.URLField(max_length=500)
    intentos = models.PositiveSmallIntegerField(default=0)
    disponible_desde = models.DateTimeField(db_index=True)
    enviada = models.DateTimeField(null=True, blank=True)
    error = models.CharField(max_length=300, blank=True)

    class Meta:
        verbose_name = 'Notificación de domicilio'
        verbose_name_plural = 'Notificaciones de domicilio'
        constraints = [
            models.UniqueConstraint(
                fields=['evento', 'canal', 'destino'],
                name='tienda_aviso_domicilio_destino_unico',
            ),
        ]


class OperacionDomicilio(models.Model):
    """Auditoría de acciones del módulo (asignaciones, cambios, etc.)."""

    empresa = models.ForeignKey('tenants.Empresa', on_delete=models.PROTECT)
    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    accion = models.CharField(max_length=40)
    objeto_id = models.PositiveBigIntegerField()
    nota = models.TextField(default='', blank=True)
    creado = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-creado', '-pk']
        verbose_name = 'Operación de domicilio'
        verbose_name_plural = 'Operaciones de domicilio'

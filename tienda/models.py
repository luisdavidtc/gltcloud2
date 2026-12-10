"""
Módulo Tienda Online (multiempresa).

Principios de diseño (ver también `tienda/services.py`):

* **No hay inventario ni catálogo paralelo.** La tienda lee los mismos
  `inventory.ProductoEmpresa` (stock y precio reales por empresa) que usa el
  POS. Lo único que se agrega al inventario es el interruptor
  `ProductoEmpresa.visible_en_tienda`.
* **Reserva = descuento real de stock.** Al crear un pedido online el stock se
  descuenta de `ProductoEmpresa.stock` (así el POS y la tienda ven siempre la
  misma existencia y no hay sobreventa). Cancelar el pedido lo devuelve. El
  indicador `PedidoOnline.stock_reservado` impide devolverlo dos veces.
* **El pedido NO es una venta.** `PedidoOnline` vive aparte. La venta definitiva
  (`sales.Sale`) se registra una sola vez, manualmente, cuando el pedido está
  Entregado y hay una caja abierta (`PedidoOnline.venta`, OneToOne); esa venta
  NO vuelve a descontar stock porque ya se descontó al reservar.
* Pagos: hay dos caminos. **Manual** (transferencia, contra entrega… según las
  instrucciones en texto libre) o **en línea** con una pasarela (hoy Wompi, ver
  `tienda/pagos/`). En el pago en línea el pedido nace "pendiente de pago" con el
  stock reservado por un tiempo limitado; al aprobarse el pago se confirma solo y
  si no se paga a tiempo la reserva se libera. No hay dominios propios ni
  transportadoras: la entrega se coordina con la tienda.
"""

import uuid

from django.conf import settings
from django.core.validators import RegexValidator
from django.db import models

COLOR_HEX = RegexValidator(r'^#[0-9a-fA-F]{6}$', 'Usa un color hexadecimal de 6 dígitos, ej. #0d6efd.')
# Enlaces de banners: solo rutas internas ("/tienda/...") o http(s). Nunca `javascript:` ni `//host`.
ENLACE_SEGURO = RegexValidator(
    r'^(/(?!/)[^\s]*|https?://[^\s]+)$',
    'Usa una ruta interna (ej. /tienda/mi-tienda/?categoria=3) o una dirección que empiece por https://.',
)


class TiendaConfig(models.Model):
    """Configuración de la tienda online de UNA empresa (OneToOne)."""

    empresa = models.OneToOneField(
        'tenants.Empresa', on_delete=models.CASCADE, related_name='tienda_config', verbose_name='Empresa',
    )
    publicada = models.BooleanField(
        'Tienda abierta al público', default=False,
        help_text='Si está apagada, la tienda pública responde "no disponible" aunque el módulo esté activo.',
    )
    # Reservado para dominios propios (ej. tienda.com). TODAVÍA NO SE USA: la tienda
    # sigue sirviéndose por /tienda/<slug>/. Solo se guarda; null (no '') cuando
    # está vacío para que `unique` permita muchas empresas sin dominio.
    dominio = models.CharField(
        'Dominio propio', max_length=253, unique=True, null=True, blank=True,
        help_text='Reservado: todavía no está activo. Se usará cuando la tienda se publique en un dominio propio.',
    )

    # --- Diseño ---
    nombre_comercial = models.CharField('Nombre comercial', max_length=150, blank=True)
    eslogan = models.CharField('Eslogan', max_length=200, blank=True)
    descripcion = models.TextField('Descripción', blank=True)
    logo = models.ImageField('Logotipo', upload_to='tienda/logos/', null=True, blank=True)
    banner = models.ImageField('Banner', upload_to='tienda/banners/', null=True, blank=True)
    color_primario = models.CharField('Color principal', max_length=7, default='#0d6efd', validators=[COLOR_HEX])
    color_secundario = models.CharField('Color secundario', max_length=7, default='#212529', validators=[COLOR_HEX])

    # --- Contacto público ---
    email_contacto = models.EmailField('Correo de contacto', blank=True)
    telefono_contacto = models.CharField('Teléfono', max_length=30, blank=True)
    whatsapp_contacto = models.CharField('WhatsApp', max_length=30, blank=True)
    direccion_contacto = models.CharField('Dirección', max_length=200, blank=True)

    # --- Entrega y pago (sin integraciones: solo opciones y texto) ---
    permite_recogida = models.BooleanField('Permitir recoger en tienda', default=True)
    permite_envio = models.BooleanField('Permitir envío a domicilio', default=False)
    instrucciones_entrega = models.TextField(
        'Instrucciones de entrega', blank=True,
        help_text='Costos, zonas y tiempos de envío o dirección de recogida. Se muestra al cliente.',
    )
    instrucciones_pago = models.TextField(
        'Instrucciones de pago', blank=True,
        help_text='Cómo pagar (transferencia, contra entrega, etc.). La tienda no procesa pagos en línea.',
    )
    mostrar_agotados = models.BooleanField(
        'Mostrar productos agotados', default=False,
        help_text='Si está activo, los agotados aparecen marcados como "Agotado" y no se pueden comprar.',
    )

    # --- Temas visuales (ver `tienda/temas.py`) ---
    # La selección vive en la fila de la empresa: nunca en una variable global ni en cookie.
    tema = models.CharField(
        'Tema visual', max_length=30, default='comercial',
        help_text='Código del tema registrado en tienda/temas.py. Un valor desconocido cae al tema predeterminado.',
    )
    usar_colores_del_tema = models.BooleanField(
        'Usar los colores del tema', default=True,
        help_text='Si está activo, la tienda usa la paleta del tema; si no, los colores principal y secundario de la empresa.',
    )
    tipografia = models.CharField(
        'Tipografía', max_length=15, default='tema',
        choices=[
            ('tema', 'La del tema'), ('moderna', 'Moderna (sans-serif)'),
            ('clasica', 'Clásica (serif)'), ('redondeada', 'Redondeada'),
        ],
    )
    mensaje_promocional = models.CharField(
        'Mensaje promocional', max_length=160, blank=True,
        help_text='Se muestra en la franja superior de la tienda (ej. "Envío gratis desde $150.000").',
    )
    texto_pie = models.CharField('Texto del pie de página', max_length=255, blank=True)
    instagram_url = models.URLField('Instagram', blank=True)
    facebook_url = models.URLField('Facebook', blank=True)
    tiktok_url = models.URLField('TikTok', blank=True)
    mostrar_barra_superior = models.BooleanField('Mostrar franja superior', default=True)
    mostrar_contacto_encabezado = models.BooleanField('Mostrar contacto en el encabezado', default=True)
    mostrar_categorias_inicio = models.BooleanField('Mostrar categorías en el inicio', default=True)
    mostrar_destacados = models.BooleanField('Mostrar productos destacados', default=True)
    mostrar_novedades = models.BooleanField('Mostrar novedades', default=True)

    # --- Pago en línea (pasarela). Las llaves se guardan CIFRADAS (tienda/cifrado.py) ---
    pago_en_linea = models.BooleanField(
        'Cobrar en línea', default=False,
        help_text='Permite al cliente pagar con tarjeta, PSE, Nequi, etc. a través de la pasarela.',
    )
    proveedor_pago = models.CharField('Proveedor de pagos', max_length=20, default='wompi')
    wompi_llave_publica = models.CharField('Llave pública de Wompi', max_length=80, blank=True)
    wompi_secreto_integridad = models.TextField('Secreto de integridad (cifrado)', blank=True)
    wompi_secreto_eventos = models.TextField('Secreto de eventos (cifrado)', blank=True)
    pago_manual_permitido = models.BooleanField(
        'Permitir también pago manual', default=True,
        help_text='Si está activo, el cliente puede elegir pagar contra entrega / transferencia según tus instrucciones.',
    )
    minutos_pago = models.PositiveSmallIntegerField(
        'Minutos para pagar', default=30,
        help_text='Tiempo que se reserva el stock mientras el cliente paga. Pasado ese tiempo el pedido se cancela y el stock se libera.',
    )

    # Consecutivo de pedidos por empresa (se incrementa con la fila bloqueada).
    ultimo_numero_pedido = models.PositiveIntegerField(default=0, editable=False)
    fecha_actualizacion = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Configuración de tienda online'
        verbose_name_plural = 'Configuraciones de tienda online'

    def __str__(self):
        return f'Tienda online de {self.empresa}'

    # --- Ayudas del pago en línea ---
    @property
    def wompi_ambiente(self):
        from .pagos import wompi
        return wompi.ambiente_de(self.wompi_llave_publica)

    @property
    def wompi_secretos_legibles(self):
        from . import cifrado
        return bool(cifrado.descifrar(self.wompi_secreto_integridad) and cifrado.descifrar(self.wompi_secreto_eventos))

    @property
    def wompi_configurado(self):
        return bool(self.wompi_ambiente and self.wompi_secretos_legibles)

    @property
    def pago_en_linea_disponible(self):
        """True solo si el cobro en línea está activado Y completamente configurado."""
        return bool(self.pago_en_linea and self.proveedor_pago == 'wompi' and self.wompi_configurado)


    @classmethod
    def para_empresa(cls, empresa):
        """Config de la empresa (se crea con valores por defecto si no existe,
        precargando nombre y contacto desde `tenants.Empresa`)."""
        config, _ = cls.objects.get_or_create(
            empresa=empresa,
            defaults={
                'nombre_comercial': empresa.nombre_comercial,
                'email_contacto': empresa.email,
                'telefono_contacto': empresa.telefono,
                'whatsapp_contacto': empresa.whatsapp,
                'direccion_contacto': empresa.direccion,
            },
        )
        return config

    @property
    def nombre_visible(self):
        return self.nombre_comercial or self.empresa.nombre_comercial


class TiendaBanner(models.Model):
    """Banner de la página de inicio de UNA empresa. Solo presentación."""

    class Posicion(models.TextChoices):
        PRINCIPAL = 'principal', 'Principal (carrusel grande)'
        SECUNDARIO = 'secundario', 'Secundario (junto al principal)'
        PROMOCIONAL = 'promocional', 'Promocional (franja ancha)'

    empresa = models.ForeignKey('tenants.Empresa', on_delete=models.CASCADE, related_name='tienda_banners')
    posicion = models.CharField('Posición', max_length=12, choices=Posicion.choices, default=Posicion.PRINCIPAL)
    imagen = models.ImageField('Imagen', upload_to='tienda/banners/')
    titulo = models.CharField('Título', max_length=120, blank=True)
    subtitulo = models.CharField('Subtítulo', max_length=200, blank=True)
    texto_boton = models.CharField('Texto del botón', max_length=40, blank=True)
    enlace = models.CharField('Enlace', max_length=300, blank=True, validators=[ENLACE_SEGURO])
    orden = models.PositiveSmallIntegerField('Orden', default=0)
    activo = models.BooleanField('Activo', default=True)

    class Meta:
        verbose_name = 'Banner de tienda'
        verbose_name_plural = 'Banners de tienda'
        ordering = ['posicion', 'orden', 'id']

    def __str__(self):
        return f'{self.get_posicion_display()}: {self.titulo or self.pk}'


class TiendaCategoriaDestacada(models.Model):
    """Categoría que la empresa quiere resaltar en su inicio, con su orden."""

    empresa = models.ForeignKey('tenants.Empresa', on_delete=models.CASCADE, related_name='tienda_categorias_destacadas')
    categoria = models.ForeignKey('inventory.Category', on_delete=models.CASCADE, related_name='+')
    orden = models.PositiveSmallIntegerField('Orden', default=0)
    imagen = models.ImageField('Imagen', upload_to='tienda/categorias/', null=True, blank=True)

    class Meta:
        verbose_name = 'Categoría destacada'
        verbose_name_plural = 'Categorías destacadas'
        ordering = ['orden', 'id']
        constraints = [
            models.UniqueConstraint(fields=['empresa', 'categoria'], name='tienda_catdest_unica_por_empresa'),
        ]


class TiendaProductoDestacado(models.Model):
    """Marca un `ProductoEmpresa` como destacado. No copia datos del producto:
    precio, stock e imagen se leen siempre del inventario real."""

    empresa = models.ForeignKey('tenants.Empresa', on_delete=models.CASCADE, related_name='tienda_productos_destacados')
    producto_empresa = models.ForeignKey('inventory.ProductoEmpresa', on_delete=models.CASCADE, related_name='+')
    orden = models.PositiveSmallIntegerField('Orden', default=0)

    class Meta:
        verbose_name = 'Producto destacado'
        verbose_name_plural = 'Productos destacados'
        ordering = ['orden', 'id']
        constraints = [
            models.UniqueConstraint(fields=['empresa', 'producto_empresa'], name='tienda_proddest_unico_por_empresa'),
        ]

    def clean(self):
        from django.core.exceptions import ValidationError
        if self.producto_empresa_id and self.producto_empresa.empresa_id != self.empresa_id:
            raise ValidationError('El producto pertenece a otra empresa.')


class TiendaProductoImagen(models.Model):
    """Foto adicional de un producto para la galería de la tienda de UNA empresa.

    La foto principal sigue siendo `inventory.Product.imagen` (no se duplica ni
    se toca el inventario); estas son las demás. Se guardan por (empresa,
    producto) para que dos empresas que comparten un producto del catálogo
    global no vean las fotos de la otra."""

    empresa = models.ForeignKey('tenants.Empresa', on_delete=models.CASCADE, related_name='tienda_fotos_producto')
    producto = models.ForeignKey('inventory.Product', on_delete=models.CASCADE, related_name='+')
    imagen = models.ImageField('Foto', upload_to='tienda/productos/')
    orden = models.PositiveSmallIntegerField('Orden', default=0)
    fecha_creacion = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = 'Foto de producto (tienda)'
        verbose_name_plural = 'Fotos de producto (tienda)'
        ordering = ['orden', 'id']
        indexes = [models.Index(fields=['empresa', 'producto'], name='tienda_foto_emp_prod_idx')]


class PedidoOnline(models.Model):
    """Pedido hecho desde la tienda pública."""

    class Estado(models.TextChoices):
        PENDIENTE = 'pendiente', 'Pendiente'
        CONFIRMADO = 'confirmado', 'Confirmado'
        EN_PREPARACION = 'en_preparacion', 'En preparación'
        LISTO = 'listo', 'Listo para entregar'
        ENVIADO = 'enviado', 'Enviado'
        ENTREGADO = 'entregado', 'Entregado'
        CANCELADO = 'cancelado', 'Cancelado'

    class Entrega(models.TextChoices):
        RECOGIDA = 'recogida', 'Recoger en tienda'
        ENVIO = 'envio', 'Envío a domicilio'

    empresa = models.ForeignKey(
        'tenants.Empresa', on_delete=models.CASCADE, related_name='pedidos_online', verbose_name='Empresa',
    )
    numero = models.PositiveIntegerField('Número', help_text='Consecutivo por empresa.')
    token = models.UUIDField(
        'Código de seguimiento', default=uuid.uuid4, unique=True, editable=False,
        help_text='Identificador no adivinable con el que el cliente consulta su pedido.',
    )
    clave_idempotencia = models.CharField(
        max_length=64, null=True, blank=True, editable=False,
        help_text='Evita pedidos duplicados si el cliente envía dos veces el mismo formulario.',
    )
    estado = models.CharField('Estado', max_length=20, choices=Estado.choices, default=Estado.PENDIENTE, db_index=True)
    tipo_entrega = models.CharField('Entrega', max_length=10, choices=Entrega.choices, default=Entrega.RECOGIDA)

    cliente_nombre = models.CharField('Nombre', max_length=150)
    cliente_documento = models.CharField('Documento', max_length=30, blank=True)
    cliente_telefono = models.CharField('Teléfono', max_length=30)
    cliente_email = models.EmailField('Correo', blank=True)
    direccion_entrega = models.CharField('Dirección de entrega', max_length=200, blank=True)
    ciudad_entrega = models.CharField('Ciudad', max_length=100, blank=True)
    barrio_entrega = models.CharField('Barrio de entrega', max_length=100, blank=True)
    latitud_entrega = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    longitud_entrega = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    tarifa_domicilio = models.DecimalField('Tarifa operativa de domicilio', max_digits=12, decimal_places=2, default=0)
    notas_cliente = models.TextField('Notas del cliente', blank=True)

    cupon_codigo = models.CharField('Cupón aplicado', max_length=40, blank=True)
    cupon_documento = models.CharField(max_length=30, blank=True, editable=False)
    cupon_productos = models.JSONField(default=list, blank=True, editable=False)
    cupon_descuento = models.DecimalField(max_digits=14, decimal_places=2, default=0, editable=False)
    cupon_porcentaje = models.DecimalField(max_digits=5, decimal_places=2, default=0)
    subtotal = models.DecimalField('Subtotal', max_digits=14, decimal_places=2, default=0)
    total = models.DecimalField('Total', max_digits=14, decimal_places=2, default=0)

    stock_reservado = models.BooleanField(
        'Stock reservado', default=False,
        help_text='True mientras las unidades de este pedido están descontadas del inventario.',
    )
    medio_pago = models.CharField(
        'Medio de pago', max_length=10, default='manual',
        choices=[('manual', 'Manual (contra entrega / transferencia)'), ('en_linea', 'En línea (pasarela)')],
    )
    estado_pago = models.CharField(
        'Estado del pago', max_length=12, default='no_aplica', db_index=True,
        choices=[
            ('no_aplica', 'No aplica'), ('pendiente', 'Pendiente de pago'), ('aprobado', 'Pagado'),
            ('rechazado', 'Rechazado'), ('anulado', 'Anulado'), ('expirado', 'Expirado'),
        ],
    )
    pago_vence_en = models.DateTimeField(
        'El pago vence', null=True, blank=True,
        help_text='Pasada esta hora, un pedido con pago en línea sin pagar se cancela y libera el stock.',
    )
    pago_aprobado_en = models.DateTimeField('Pago aprobado el', null=True, blank=True)
    venta = models.OneToOneField(
        'sales.Sale', on_delete=models.PROTECT, null=True, blank=True,
        related_name='pedido_online', verbose_name='Venta registrada',
    )
    fecha_creacion = models.DateTimeField('Fecha', auto_now_add=True)
    fecha_actualizacion = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Pedido online'
        verbose_name_plural = 'Pedidos online'
        ordering = ['-fecha_creacion', '-id']
        constraints = [
            models.UniqueConstraint(fields=['empresa', 'numero'], name='tienda_pedido_numero_unico_por_empresa'),
            models.UniqueConstraint(
                fields=['empresa', 'clave_idempotencia'], name='tienda_pedido_clave_unica_por_empresa',
            ),
        ]

    def __str__(self):
        return f'{self.numero_display} - {self.cliente_nombre}'

    @property
    def numero_display(self):
        return f'WEB-{self.numero:05d}'

    @property
    def fecha_entrega_estimada(self):
        from datetime import timedelta

        from django.utils import timezone

        from .resumen import zona_empresa

        dias = max((item.dias_entrega_bajo_pedido or 0 for item in self.items.all()), default=0)
        if dias:
            return timezone.localdate(self.fecha_creacion, zona_empresa(self.empresa)) + timedelta(days=dias)
        return None


class PedidoOnlineItem(models.Model):
    """Línea del pedido. Guarda una copia (nombre, código, precio) para que el
    pedido no cambie si luego se edita el producto."""

    pedido = models.ForeignKey(PedidoOnline, on_delete=models.CASCADE, related_name='items')
    producto = models.ForeignKey(
        'inventory.Product', on_delete=models.PROTECT, related_name='items_pedido_online',
    )
    nombre = models.CharField(max_length=150)
    codigo = models.CharField(max_length=50, blank=True)
    cantidad = models.PositiveIntegerField(default=1)
    precio_unitario = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    subtotal = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    dias_entrega_bajo_pedido = models.PositiveSmallIntegerField(null=True, blank=True)

    @property
    def bajo_pedido(self):
        return self.dias_entrega_bajo_pedido is not None

    class Meta:
        verbose_name = 'Ítem de pedido online'
        verbose_name_plural = 'Ítems de pedido online'
        ordering = ['id']

    def __str__(self):
        return f'{self.cantidad} x {self.nombre}'


class PagoOnline(models.Model):
    """Un INTENTO de pago en línea de un pedido (puede haber varios si el cliente
    reintenta). La `referencia` es única y es la que se firma y envía a la pasarela."""

    class Estado(models.TextChoices):
        PENDIENTE = 'pendiente', 'Pendiente'
        APROBADO = 'aprobado', 'Aprobado'
        RECHAZADO = 'rechazado', 'Rechazado'
        ANULADO = 'anulado', 'Anulado'
        ERROR = 'error', 'Error'

    empresa = models.ForeignKey('tenants.Empresa', on_delete=models.CASCADE, related_name='pagos_online')
    pedido = models.ForeignKey(PedidoOnline, on_delete=models.CASCADE, related_name='pagos')
    proveedor = models.CharField(max_length=20, default='wompi')
    referencia = models.CharField('Referencia', max_length=64, unique=True)
    transaccion_id = models.CharField('Transacción', max_length=80, blank=True)
    estado = models.CharField(max_length=12, choices=Estado.choices, default=Estado.PENDIENTE, db_index=True)
    monto = models.DecimalField(max_digits=14, decimal_places=2)
    moneda = models.CharField(max_length=3, default='COP')
    metodo = models.CharField('Método usado', max_length=30, blank=True)
    nota = models.CharField(max_length=255, blank=True)
    fecha_creacion = models.DateTimeField(auto_now_add=True)
    fecha_actualizacion = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Pago online'
        verbose_name_plural = 'Pagos online'
        ordering = ['-fecha_creacion', '-id']

    def __str__(self):
        return f'{self.referencia} ({self.get_estado_display()})'


class PagoWebhook(models.Model):
    """Bitácora de eventos recibidos de la pasarela (auditoría). Guarda solo los
    campos necesarios, nunca datos de tarjeta ni secretos."""

    empresa = models.ForeignKey('tenants.Empresa', on_delete=models.CASCADE, related_name='pagos_webhooks')
    proveedor = models.CharField(max_length=20, default='wompi')
    evento = models.CharField(max_length=40, blank=True)
    transaccion_id = models.CharField(max_length=80, blank=True)
    referencia = models.CharField(max_length=64, blank=True)
    estado_recibido = models.CharField(max_length=20, blank=True)
    firma_valida = models.BooleanField(default=False)
    resultado = models.CharField(max_length=120, blank=True)
    fecha = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = 'Evento de pasarela'
        verbose_name_plural = 'Eventos de pasarela'
        ordering = ['-fecha', '-id']
        indexes = [models.Index(fields=['empresa', 'fecha'], name='tienda_whook_emp_fecha_idx')]


class PedidoOnlineEvento(models.Model):
    """Historial de cambios de estado de un pedido."""

    pedido = models.ForeignKey(PedidoOnline, on_delete=models.CASCADE, related_name='eventos')
    estado_anterior = models.CharField(max_length=20, blank=True)
    estado_nuevo = models.CharField(max_length=20)
    usuario = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='+',
    )
    nota = models.CharField(max_length=255, blank=True)
    fecha = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = 'Evento de pedido online'
        verbose_name_plural = 'Eventos de pedido online'
        ordering = ['fecha', 'id']

# Registro de los modelos de despacho en la aplicación existente de Tienda.
from .domicilios_models import (ConfiguracionDomicilios, Domiciliario, EventoDomicilio,
                                 NotificacionDomicilio, OperacionDomicilio, ServicioDomicilio, ZonaDomicilio)
class DisenoTienda(models.Model):
    tienda = models.OneToOneField(TiendaConfig, on_delete=models.CASCADE, related_name='diseno_visual')
    borrador = models.JSONField(default=dict)
    publicado = models.JSONField(default=dict)
    revision = models.PositiveIntegerField(default=0)
    codigo_haircare = models.JSONField(default=dict, blank=True)


class VersionDisenoTienda(models.Model):
    diseno = models.ForeignKey(DisenoTienda, on_delete=models.CASCADE, related_name='versiones')
    numero = models.PositiveIntegerField()
    documento = models.JSONField()
    accion = models.CharField(max_length=12)
    conversacion = models.JSONField(default=list)
    fecha = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-numero']
        constraints = [models.UniqueConstraint(fields=['diseno', 'numero'], name='tienda_diseno_version_unica')]


class SuscripcionNovedades(models.Model):
    tienda = models.ForeignKey(TiendaConfig, on_delete=models.CASCADE, related_name='suscripciones_novedades')
    email = models.EmailField()
    fecha = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['tienda', 'email'], name='tienda_novedades_email_unico')]


from .analitica_models import CarritoMedido, VisitaTienda  # noqa: E402,F401
from .guias_models import GuiaEnvio  # noqa: E402,F401


class ConsultaPublicaLimite(models.Model):
    clave = models.CharField(max_length=64, primary_key=True)
    intentos = models.PositiveSmallIntegerField(default=0)
    vence = models.DateTimeField(db_index=True)

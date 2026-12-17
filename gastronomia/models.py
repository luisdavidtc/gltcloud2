from django.core.exceptions import ValidationError
from django.db import models
from secrets import token_urlsafe
from pathlib import Path
from uuid import uuid4


def ruta_imagen_carta(instance, filename):
    extension = Path(filename).suffix.lower().lstrip('.')[:10] or 'jpg'
    return f'gastronomia/carta/r2-{uuid4().hex}.{extension}'


class Modalidad(models.TextChoices):
    MESA = 'mesa', 'Servicio a la mesa'
    CAFETERIA = 'cafeteria', 'Cafetería'
    PANADERIA = 'panaderia', 'Panadería'
    BAR = 'bar', 'Bar'
    RAPIDAS = 'rapidas', 'Comidas rápidas'
    AUTOSERVICIO = 'autoservicio', 'Autoservicio'
    MOSTRADOR = 'mostrador', 'Venta en mostrador'
    AMBULANTE = 'ambulante', 'Venta ambulante'
    LLEVAR = 'llevar', 'Pedidos para llevar'
    DOMICILIO = 'domicilio', 'Domicilios'


def validar_modalidades(valor):
    if (not isinstance(valor, list) or not valor
            or any(not isinstance(codigo, str) or codigo not in Modalidad.values for codigo in valor)
            or len(valor) != len(set(valor))):
        raise ValidationError('Selecciona una o varias modalidades válidas, sin repetir.')


class ConfiguracionGastronomica(models.Model):
    empresa = models.OneToOneField(
        'tenants.Empresa', on_delete=models.PROTECT, related_name='configuracion_gastronomica',
    )
    modalidades = models.JSONField(validators=[validar_modalidades])
    actualizada = models.DateTimeField(auto_now=True)

    def nombres_modalidades(self):
        return [Modalidad(codigo).label for codigo in self.modalidades]


class Clasificacion(models.TextChoices):
    MATERIA = 'materia', 'Materia prima'
    INGREDIENTE = 'ingrediente', 'Ingrediente'
    EMPAQUE = 'empaque', 'Insumo o empaque'
    SEMIELABORADO = 'semielaborado', 'Semielaborado'
    TERMINADO = 'terminado', 'Producto terminado'
    RECETA = 'receta', 'Producto elaborado mediante receta'
    DIRECTO = 'directo', 'Producto de venta directa'


class FichaInsumo(models.Model):
    producto_empresa = models.OneToOneField(
        'inventory.ProductoEmpresa', on_delete=models.PROTECT, related_name='ficha_gastronomica',
    )
    clasificacion = models.CharField(max_length=20, choices=Clasificacion.choices)
    densidad_g_ml = models.DecimalField(
        'Densidad en gramos por mililitro', max_digits=12, decimal_places=6, null=True, blank=True,
        help_text='Solo se necesita para convertir entre masa y volumen de este ingrediente.',
    )

    class Meta:
        constraints = [
            models.CheckConstraint(condition=models.Q(densidad_g_ml__isnull=True) | models.Q(densidad_g_ml__gt=0),
                                   name='gastronomia_densidad_positiva'),
        ]


class VersionReceta(models.Model):
    producto_empresa = models.ForeignKey(
        'inventory.ProductoEmpresa', on_delete=models.PROTECT, related_name='versiones_receta',
    )
    numero = models.PositiveIntegerField()
    porciones = models.PositiveIntegerField()
    minutos = models.PositiveIntegerField(default=0)
    instrucciones = models.TextField(blank=True)
    rendimiento_bruto = models.DecimalField(max_digits=14, decimal_places=6, null=True, blank=True)
    rendimiento_neto = models.DecimalField(max_digits=14, decimal_places=6, null=True, blank=True)
    ingredientes = models.JSONField(editable=False)
    costo_total = models.DecimalField(max_digits=18, decimal_places=2)
    costo_porcion = models.DecimalField(max_digits=18, decimal_places=2)
    creada = models.DateTimeField(auto_now_add=True)
    autor = models.ForeignKey('accounts.CustomUser', on_delete=models.PROTECT)

    class Meta:
        ordering = ['-numero']
        constraints = [
            models.CheckConstraint(
                condition=(
                    models.Q(rendimiento_bruto__isnull=True, rendimiento_neto__isnull=True)
                    | models.Q(rendimiento_bruto__isnull=False, rendimiento_neto__isnull=False,
                               rendimiento_neto__gt=0, rendimiento_bruto__gte=models.F('rendimiento_neto'))
                ),
                name='gastro_receta_rendimiento_valido',
            ),
            models.UniqueConstraint(fields=['producto_empresa', 'numero'], name='gastronomia_version_receta_unica'),
            models.CheckConstraint(condition=models.Q(numero__gte=1, porciones__gte=1),
                                   name='gastronomia_version_y_porciones_positivas'),
        ]


class LoteGastronomico(models.Model):
    existencia = models.ForeignKey(
        'inventory.ExistenciaBodega', on_delete=models.PROTECT, related_name='lotes_gastronomicos',
    )
    codigo = models.CharField('Código de lote', max_length=64)
    elaboracion = models.DateField('Fecha de elaboración', null=True, blank=True)
    vencimiento = models.DateField('Fecha de vencimiento')
    cantidad = models.DecimalField(max_digits=12, decimal_places=3)
    actualizado = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['vencimiento', 'elaboracion', 'pk']
        constraints = [
            models.UniqueConstraint(fields=['existencia', 'codigo'], name='gastro_lote_codigo_existencia'),
            models.CheckConstraint(condition=models.Q(cantidad__gte=0), name='gastro_lote_cantidad_no_negativa'),
            models.CheckConstraint(
                condition=models.Q(elaboracion__isnull=True) | models.Q(elaboracion__lte=models.F('vencimiento')),
                name='gastro_lote_fechas_validas',
            ),
        ]
        indexes = [models.Index(fields=['existencia', 'vencimiento'], name='gastro_lote_fefo_idx')]


class EstacionPreparacion(models.TextChoices):
    COCINA = 'cocina', 'Cocina'
    BAR = 'bar', 'Barra'
    POSTRES = 'postres', 'Postres'


class PlatoMenu(models.Model):
    estacion = models.CharField(max_length=8, choices=EstacionPreparacion.choices, default=EstacionPreparacion.COCINA)
    producto_empresa = models.OneToOneField(
        'inventory.ProductoEmpresa', on_delete=models.CASCADE, related_name='plato_menu',
    )
    visible = models.BooleanField(default=True)
    descripcion = models.TextField(blank=True, max_length=1000)
    imagen = models.ImageField(upload_to=ruta_imagen_carta, blank=True, null=True)
    opciones = models.TextField(
        blank=True, max_length=500,
        help_text='Opciones o adicionales que el cliente puede solicitar, separados por comas.',
    )


class PoliticaStockReceta(models.TextChoices):
    ALERTA = 'alerta', 'Permitir con alerta'
    CONFIRMAR = 'confirmar', 'Pedir confirmación'
    BLOQUEAR = 'bloquear', 'Bloquear la venta'


class ConfiguracionConsumo(models.Model):
    empresa = models.OneToOneField('tenants.Empresa', on_delete=models.CASCADE)
    politica = models.CharField(max_length=12, choices=PoliticaStockReceta.choices, default=PoliticaStockReceta.ALERTA)
    bodega = models.ForeignKey('inventory.Bodega', on_delete=models.PROTECT, blank=True, null=True)


class DescuentoPorReceta(models.Model):
    producto_empresa = models.OneToOneField('inventory.ProductoEmpresa', on_delete=models.CASCADE)


class ConsumoRecetaPOS(models.Model):
    item = models.OneToOneField('sales.SaleItem', on_delete=models.PROTECT, related_name='consumo_receta')
    version = models.ForeignKey(VersionReceta, on_delete=models.PROTECT)
    versiones = models.JSONField(default=dict)
    reintegrado = models.DecimalField(max_digits=12, decimal_places=3, default=0)


class SolicitudVentaReceta(models.Model):
    empresa = models.ForeignKey('tenants.Empresa', on_delete=models.PROTECT)
    usuario = models.ForeignKey('accounts.CustomUser', on_delete=models.PROTECT)
    token = models.CharField(max_length=32)
    venta = models.OneToOneField('sales.Sale', on_delete=models.PROTECT)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=('empresa', 'usuario', 'token'), name='gastro_pos_token_unico'),
        ]


class ZonaSalon(models.Model):
    empresa = models.ForeignKey('tenants.Empresa', on_delete=models.CASCADE)
    nombre = models.CharField(max_length=60)
    activa = models.BooleanField(default=True)

    class Meta:
        ordering = ('nombre', 'pk')
        constraints = [
            models.UniqueConstraint(fields=('empresa', 'nombre'), name='gastro_zona_nombre_empresa'),
        ]

    def __str__(self):
        return self.nombre


class MesaSalon(models.Model):
    zona = models.ForeignKey(ZonaSalon, on_delete=models.PROTECT, related_name='mesas')
    nombre = models.CharField(max_length=30)
    capacidad = models.PositiveSmallIntegerField(default=4)
    activa = models.BooleanField(default=True)
    por_limpiar = models.BooleanField(default=False)
    mesero_asignado = models.ForeignKey(
        'accounts.CustomUser', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='mesas_gastronomicas_asignadas',
    )
    qr_token = models.CharField(max_length=64, blank=True, default='', unique=True)
    qr_pausada_hasta = models.DateTimeField(null=True, blank=True)
    qr_rechazos = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ('nombre', 'pk')
        constraints = [
            models.UniqueConstraint(fields=('zona', 'nombre'), name='gastro_mesa_nombre_zona'),
            models.CheckConstraint(condition=models.Q(capacidad__gte=1), name='gastro_mesa_capacidad_valida'),
        ]

    def save(self, *args, **kwargs):
        if not self.qr_token:
            self.qr_token = token_urlsafe(32)
        super().save(*args, **kwargs)

    def __str__(self):
        return self.nombre


class PedidoSalon(models.Model):
    class Estado(models.TextChoices):
        ABIERTO = 'abierto', 'Ocupada'
        CUENTA = 'cuenta', 'Cuenta solicitada'
        CANCELADO = 'cancelado', 'Cancelado'
        CERRADO = 'cerrado', 'Cerrado'
        UNIDO = 'unido', 'Unido'

    empresa = models.ForeignKey('tenants.Empresa', on_delete=models.PROTECT)
    mesa = models.ForeignKey(MesaSalon, on_delete=models.PROTECT, null=True, blank=True, related_name='pedidos')
    mesero = models.ForeignKey('accounts.CustomUser', on_delete=models.PROTECT)
    estado = models.CharField(max_length=12, choices=Estado.choices, default=Estado.ABIERTO)
    comensales = models.PositiveSmallIntegerField(default=1)
    creado = models.DateTimeField(auto_now_add=True)
    cerrado = models.DateTimeField(null=True, blank=True)
    cobro_usuario = models.ForeignKey(
        'accounts.CustomUser', on_delete=models.PROTECT, null=True, blank=True,
        related_name='cuentas_salon_en_cobro',
    )
    cobro_hasta = models.DateTimeField(null=True, blank=True)
    cobro_token = models.CharField(max_length=32, blank=True, default='')
    origen_qr = models.BooleanField(default=False)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=('mesa',), condition=models.Q(
                    mesa__isnull=False, estado__in=('abierto', 'cuenta'), origen_qr=False,
                ),
                name='gastro_un_pedido_activo_por_mesa',
            ),
        ]


class AccesoCobroSalon(models.Model):
    """Permiso individual para que un mesero use el POS solo para cobrar cuentas."""
    empresa = models.ForeignKey('tenants.Empresa', on_delete=models.CASCADE)
    usuario = models.ForeignKey('accounts.CustomUser', on_delete=models.CASCADE, related_name='accesos_cobro_salon')
    puede_cobrar = models.BooleanField(default=False)
    actualizado = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=('empresa', 'usuario'), name='gastro_permiso_cobro_usuario_empresa'),
        ]


class ComandaSalon(models.Model):
    pedido = models.ForeignKey(PedidoSalon, on_delete=models.PROTECT, related_name='comandas')
    estacion = models.CharField(max_length=8, choices=EstacionPreparacion.choices)
    creada = models.DateTimeField(auto_now_add=True)
    mesero = models.ForeignKey('accounts.CustomUser', on_delete=models.PROTECT)
    ronda = models.PositiveIntegerField()
    
    class Meta:
        constraints = [
            models.UniqueConstraint(fields=('pedido', 'estacion', 'ronda'), name='gastro_comanda_ronda_estacion'),
        ]


class LineaSalon(models.Model):
    class EstadoQR(models.TextChoices):
        CONFIRMADA = 'confirmada', 'Confirmada'
        PENDIENTE = 'pendiente', 'Por confirmar'
        RECHAZADA = 'rechazada', 'Rechazada'

    venta = models.ForeignKey('sales.Sale', on_delete=models.PROTECT, null=True, blank=True, related_name='lineas_salon')

    comanda = models.ForeignKey(ComandaSalon, on_delete=models.PROTECT, null=True, blank=True, related_name='lineas')
    estacion = models.CharField(max_length=8, choices=EstacionPreparacion.choices, default=EstacionPreparacion.COCINA)
    pedido = models.ForeignKey(PedidoSalon, on_delete=models.PROTECT, related_name='lineas')
    plato = models.ForeignKey(PlatoMenu, on_delete=models.PROTECT)
    nombre = models.CharField(max_length=150)
    precio = models.DecimalField(max_digits=12, decimal_places=2)
    cantidad = models.PositiveSmallIntegerField(default=1)
    indicaciones = models.CharField(max_length=250, blank=True)
    anulada = models.DateTimeField(null=True, blank=True)
    motivo_anulacion = models.CharField(max_length=200, blank=True)
    anulada_por = models.ForeignKey('accounts.CustomUser', on_delete=models.PROTECT, null=True, blank=True)
    cliente_qr = models.ForeignKey('gastronomia.ClienteSalonQR', on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name='lineas')
    estado_qr = models.CharField(max_length=12, choices=EstadoQR.choices, default=EstadoQR.CONFIRMADA)
    motivo_rechazo_qr = models.CharField(max_length=150, blank=True)
    qr_confirmada_por = models.ForeignKey('accounts.CustomUser', on_delete=models.SET_NULL, null=True, blank=True,
                                          related_name='lineas_qr_confirmadas')
    qr_confirmada_en = models.DateTimeField(null=True, blank=True)
    creada = models.DateTimeField(auto_now_add=True)

    @property
    def subtotal(self):
        return self.precio * self.cantidad


class ConfiguracionSalon(models.Model):
    empresa = models.OneToOneField('tenants.Empresa', on_delete=models.CASCADE)
    activo = models.BooleanField(default=False)


class ConfiguracionMenuDigital(models.Model):
    """Configuración de la carta pública de una empresa gastronómica."""
    empresa = models.OneToOneField('tenants.Empresa', on_delete=models.CASCADE,
                                   related_name='menu_digital')
    activo = models.BooleanField(default=False)
    max_unidades_por_persona = models.PositiveSmallIntegerField(default=4)
    max_pedidos_sin_confirmar = models.PositiveSmallIntegerField(default=2)
    alerta_confirmacion_segundos = models.PositiveSmallIntegerField(default=300)
    mensaje_bienvenida = models.CharField(max_length=250, blank=True)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=models.Q(max_unidades_por_persona__gte=1),
                                   name='gastro_qr_limite_unidades_positivo'),
            models.CheckConstraint(condition=models.Q(max_pedidos_sin_confirmar__gte=1),
                                   name='gastro_qr_limite_pendientes_positivo'),
        ]


class ClienteSalonQR(models.Model):
    """Identidad seudónima que solo vive en la sesión del navegador del cliente."""
    empresa = models.ForeignKey('tenants.Empresa', on_delete=models.CASCADE)
    mesa = models.ForeignKey('gastronomia.MesaSalon', on_delete=models.CASCADE, related_name='clientes_qr')
    pedido = models.ForeignKey('gastronomia.PedidoSalon', on_delete=models.CASCADE, related_name='clientes_qr')
    sesion_digest = models.CharField(max_length=64)
    nombre = models.CharField(max_length=60)
    comensales = models.PositiveSmallIntegerField(default=1)
    creado = models.DateTimeField(auto_now_add=True)
    actividad = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=('mesa', 'sesion_digest'), name='gastro_qr_sesion_mesa_unica')]


class SolicitudUnionQR(models.Model):
    class Estado(models.TextChoices):
        PENDIENTE = 'pendiente', 'Por responder'
        ACEPTADA = 'aceptada', 'Aceptada'
        RECHAZADA = 'rechazada', 'Rechazada'

    desde = models.ForeignKey(ClienteSalonQR, on_delete=models.CASCADE, related_name='solicitudes_enviadas')
    hacia = models.ForeignKey(ClienteSalonQR, on_delete=models.CASCADE, related_name='solicitudes_recibidas')
    estado = models.CharField(max_length=12, choices=Estado.choices, default=Estado.PENDIENTE)
    creada = models.DateTimeField(auto_now_add=True)
    respondida = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=('desde', 'hacia'), condition=models.Q(estado='pendiente'),
                                               name='gastro_qr_union_pendiente_unica')]


class AvisoMesaQR(models.Model):
    class Tipo(models.TextChoices):
        MESERO = 'mesero', 'Llamar al mesero'
        CUENTA = 'cuenta', 'Pedir la cuenta'

    mesa = models.ForeignKey(MesaSalon, on_delete=models.CASCADE, related_name='avisos_qr')
    pedido = models.ForeignKey(PedidoSalon, on_delete=models.CASCADE, null=True, blank=True,
                               related_name='avisos_qr')
    cliente = models.ForeignKey(ClienteSalonQR, on_delete=models.SET_NULL, null=True, blank=True)
    tipo = models.CharField(max_length=12, choices=Tipo.choices)
    creada = models.DateTimeField(auto_now_add=True)
    atendida = models.DateTimeField(null=True, blank=True)
    atendida_por = models.ForeignKey('accounts.CustomUser', on_delete=models.SET_NULL, null=True, blank=True)

    class Meta:
        indexes = [models.Index(fields=('mesa', 'tipo', 'creada'), name='gastro_qr_aviso_mesa_idx')]


class AccionMenuQR(models.Model):
    """Contador durable para limitar acciones públicas por mesa y cliente."""
    mesa = models.ForeignKey(MesaSalon, on_delete=models.CASCADE, related_name='acciones_qr')
    cliente_digest = models.CharField(max_length=64)
    ip_digest = models.CharField(max_length=64)
    accion = models.CharField(max_length=16)
    creada = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [models.Index(fields=('mesa', 'creada'), name='gastro_qr_accion_mesa_idx'),
                   models.Index(fields=('cliente_digest', 'creada'), name='gastro_qr_accion_cliente_idx')]

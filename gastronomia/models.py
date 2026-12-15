from django.core.exceptions import ValidationError
from django.db import models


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

    class Meta:
        ordering = ('nombre', 'pk')
        constraints = [
            models.UniqueConstraint(fields=('zona', 'nombre'), name='gastro_mesa_nombre_zona'),
            models.CheckConstraint(condition=models.Q(capacidad__gte=1), name='gastro_mesa_capacidad_valida'),
        ]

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

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=('mesa',), condition=models.Q(mesa__isnull=False, estado__in=('abierto', 'cuenta')),
                name='gastro_un_pedido_activo_por_mesa',
            ),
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

    @property
    def subtotal(self):
        return self.precio * self.cantidad


class ConfiguracionSalon(models.Model):
    empresa = models.OneToOneField('tenants.Empresa', on_delete=models.CASCADE)
    activo = models.BooleanField(default=False)

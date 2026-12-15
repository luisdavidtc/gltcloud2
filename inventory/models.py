"""
Modelos de la app inventory.

Entrega 1 del plan multiempresa (ver /tenants/ROADMAP.md): `Category` y
`Product` ahora pertenecen a una `Empresa` (tenants.Empresa). El campo se
agregó en 3 migraciones seguras y reversibles (nullable -> backfill ->
NOT NULL); ver inventory/migrations/0002, 0003 y 0004.

No existen modelos `Brand` ni `Unit` separados en este proyecto — `marca` y
`modelo` son campos de texto libre dentro de `Product` (no catálogos aparte)
y no hay una unidad de medida modelada (el ERP siempre maneja unidades
enteras). Se documenta aquí por transparencia: la Entrega 1 solicitada
mencionaba esos dos modelos, pero no existen en el código real, así que no
se inventaron — se aplicó el aislamiento por empresa a los dos modelos que
sí existen en `inventory`.
"""

from decimal import Decimal

from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models

from tenants.models import Alcance

from .ia.models import BorradorProductoIA, FotoProductoIA, UsoProductoIA  # noqa: F401


class Category(models.Model):
    """Categoría de productos — catálogo maestro compartido (Fase N,
    ver tenants/PLAN_CATALOGO_MAESTRO_MULTIEMPRESA.md, sección 4).

    `empresa` pasa a significar "empresa que la creó" (dueña del
    maestro), no "única empresa que puede usarla" — quién puede usarla
    lo decide `alcance` + `CategoriaEmpresa`. `nombre` sigue sin ser
    único de forma global: la unicidad sigue siendo por empresa
    creadora (`Meta.unique_together`, sin cambios respecto a antes,
    para no romper datos ya existentes con nombres repetidos entre
    empresas creadoras distintas).
    """

    empresa = models.ForeignKey(
        'tenants.Empresa',
        on_delete=models.CASCADE,
        related_name='categorias',
        verbose_name='Empresa creadora',
    )
    nombre = models.CharField('Nombre', max_length=100)
    descripcion = models.TextField('Descripción', blank=True)
    alcance = models.CharField(
        'Alcance', max_length=15, choices=Alcance.choices, default=Alcance.PROPIO,
        help_text='A qué empresas está disponible esta categoría (ver CategoriaEmpresa).',
    )

    class Meta:
        verbose_name = 'Categoría'
        verbose_name_plural = 'Categorías'
        ordering = ['nombre']
        unique_together = [('empresa', 'nombre')]

    def __str__(self):
        return self.nombre

    def save(self, *args, **kwargs):
        campos = kwargs.get('update_fields')
        if campos is None or 'nombre' in campos:
            self.nombre = self.nombre.upper()
        super().save(*args, **kwargs)

    @classmethod
    def obtener_o_crear(cls, empresa, nombre, *, defaults=None):
        # Reutiliza las categorías históricas que todavía tienen minúsculas.
        categorias = cls.objects.filter(empresa=empresa)
        existente = categorias.filter(nombre__iexact=nombre).first()
        if existente is not None:
            return existente, False
        return categorias.get_or_create(empresa=empresa, nombre=nombre.upper(), defaults=defaults)

    def asegurar_disponible_en(self, empresa):
        """Crea (si no existe) la disponibilidad de esta categoría para
        `empresa`. Se llama en cascada desde `Product.compartir_con`
        (Fase N, sección 4 del plan: "no quiero que un producto
        compartido termine apuntando a una categoría que otra empresa
        no pueda consultar") — nunca al revés, compartir una categoría
        sola no comparte sus productos."""
        return CategoriaEmpresa.objects.get_or_create(categoria=self, empresa=empresa)[0]


class CategoriaEmpresa(models.Model):
    """Disponibilidad de una `Category` por empresa (Fase N). Sin datos
    económicos propios (las categorías no tienen precio/stock) — solo
    controla si esa empresa puede usarla."""

    categoria = models.ForeignKey(Category, on_delete=models.CASCADE, related_name='disponibilidad')
    empresa = models.ForeignKey(
        'tenants.Empresa', on_delete=models.CASCADE, related_name='categorias_disponibles',
    )
    activo = models.BooleanField('Activo en esta empresa', default=True)
    fecha_habilitado = models.DateTimeField('Fecha de habilitación', auto_now_add=True)

    class Meta:
        verbose_name = 'Disponibilidad de categoría por empresa'
        verbose_name_plural = 'Disponibilidad de categorías por empresa'
        unique_together = [('categoria', 'empresa')]

    def __str__(self):
        return f'{self.categoria} → {self.empresa}'


class TipoIVA(models.TextChoices):
    """Clasificación tributaria de un producto (DIAN Colombia).

    Se usa tanto para la clasificación de compra como la de venta de
    `Product` (son dos campos independientes, ver más abajo).
    """
    GRAVADO = 'gravado', 'Gravado'
    EXCLUIDO = 'excluido', 'Excluido'
    EXENTO = 'exento', 'Exento'


class UnidadMedida(models.TextChoices):
    UND = 'UND', 'UND · Unidad'
    KG = 'KG', 'KG · Kilogramo'
    GR = 'GR', 'GR · Gramo'
    LB = 'LB', 'LB · Libra'
    LT = 'LT', 'LT · Litro'
    ML = 'ML', 'ML · Mililitro'


class Product(models.Model):
    """Producto del inventario.

    `codigo` ya no es único de forma global: la unicidad ahora es por
    empresa (dos empresas distintas pueden usar el mismo código interno),
    ver `Meta.unique_together`.
    """

    empresa = models.ForeignKey(
        'tenants.Empresa',
        on_delete=models.CASCADE,
        related_name='productos',
        verbose_name='Empresa creadora',
    )
    alcance = models.CharField(
        'Alcance', max_length=15, choices=Alcance.choices, default=Alcance.PROPIO,
        help_text='A qué empresas está disponible este producto (ver ProductoEmpresa).',
    )
    nombre = models.CharField('Nombre', max_length=150)
    producto_base = models.ForeignKey(
        'self', null=True, blank=True, on_delete=models.PROTECT, related_name='variantes',
    )
    atributos_variante = models.JSONField(default=dict, blank=True)
    inventariable = models.BooleanField(
        'Producto inventariable', default=True,
        help_text='Los servicios no generan entradas ni salidas de inventario.',
    )
    categoria = models.ForeignKey(
        Category,
        on_delete=models.PROTECT,
        related_name='productos',
        verbose_name='Categoría',
    )
    codigo = models.CharField('Código', max_length=50)
    codigo_barras = models.CharField('Código de barras', max_length=100, blank=True)
    descripcion = models.TextField('Descripción', blank=True)
    precio_compra = models.DecimalField(
        'Precio de compra (heredado)', max_digits=12, decimal_places=2, default=0,
        help_text=(
            'Campo heredado, previo a la Fase N: dato operativo, ya no se '
            'considera compartido — cada empresa tiene su propio precio de '
            'compra en ProductoEmpresa. Se conserva sin borrar (regla de '
            'migración segura) pero el código nuevo ya no debe leerlo '
            'directamente; usar Product.para_empresa(empresa).precio_compra.'
        ),
    )
    precio_venta = models.DecimalField(
        'Precio de venta (heredado)', max_digits=12, decimal_places=2, default=0,
        help_text='Campo heredado — ver la nota de precio_compra. Usar ProductoEmpresa.',
    )
    unidad_medida = models.CharField(
        'Unidad de medida', max_length=3, choices=UnidadMedida.choices, default=UnidadMedida.UND,
    )

    stock = models.DecimalField(
        'Stock (heredado)', default=0,
        help_text='Campo heredado — ver la nota de precio_compra. Usar ProductoEmpresa.',
        max_digits=12, decimal_places=3, validators=[MinValueValidator(0)],
    )
    stock_minimo = models.DecimalField(
        'Stock mínimo (heredado)', default=0,
        help_text='Campo heredado — ver la nota de precio_compra. Usar ProductoEmpresa.',
        max_digits=12, decimal_places=3, validators=[MinValueValidator(0)],
    )
    marca = models.CharField('Marca', max_length=100, blank=True)
    modelo = models.CharField('Modelo', max_length=100, blank=True)
    imagen = models.ImageField('Imagen', upload_to='productos/', blank=True, null=True)
    fecha_creacion = models.DateTimeField('Fecha de creación', auto_now_add=True)
    fecha_modificacion = models.DateTimeField('Fecha de modificación', auto_now=True, null=True)

    # ===================== Impuestos de Compra =====================
    # Clasificación tributaria independiente de la de venta: un mismo
    # producto puede comprarse Gravado y venderse Excluido (o al revés),
    # por eso NO se comparte un solo campo entre compra y venta.
    tipo_iva_compra = models.CharField(
        'Clasificación tributaria (compra)', max_length=20,
        choices=TipoIVA.choices, default=TipoIVA.GRAVADO,
    )
    impuesto_compra_porcentaje = models.DecimalField(
        'Impuesto de compra (%)', max_digits=5, decimal_places=2, default=19,
        help_text='Solo aplica si la clasificación tributaria de compra es "Gravado".',
    )
    aplica_impoconsumo_compra = models.BooleanField(
        'Aplicar Impoconsumo en compra', default=False,
    )
    impoconsumo_compra_porcentaje = models.DecimalField(
        'Impoconsumo de compra (%)', max_digits=5, decimal_places=2, default=8,
        help_text='Solo aplica si "Aplicar Impoconsumo en compra" está activado.',
    )

    # ===================== Impuestos de Venta =====================
    tipo_iva_venta = models.CharField(
        'Clasificación tributaria (venta)', max_length=20,
        choices=TipoIVA.choices, default=TipoIVA.GRAVADO,
    )
    impuesto_venta_porcentaje = models.DecimalField(
        'Impuesto de venta (%)', max_digits=5, decimal_places=2, default=19,
        help_text='Solo aplica si la clasificación tributaria de venta es "Gravado". '
                   'Todavía no se usa en el cálculo de las ventas (Sale sigue usando '
                   'un único IVA por venta); queda preparado para cuando se conecte.',
    )

    class Meta:
        verbose_name = 'Producto'
        verbose_name_plural = 'Productos'
        ordering = ['nombre']
        unique_together = [('empresa', 'codigo')]

    def save(self, *args, **kwargs):
        campos = kwargs.get('update_fields')
        if campos:
            kwargs['update_fields'] = set(campos) | {'fecha_modificacion'}
        super().save(*args, **kwargs)

    def __str__(self):
        return f'{self.nombre} ({self.codigo})'

    @property
    def stock_bajo(self):
        """Indica si el stock (heredado, campo `Product.stock`) está en
        o por debajo del mínimo. Ver `stock_bajo_en(empresa)` para el
        cálculo correcto por empresa (Fase N)."""
        return self.stock <= self.stock_minimo

    def para_empresa(self, empresa):
        """Devuelve (creando si hace falta) el `ProductoEmpresa` de
        este producto para `empresa` — para cuando se va a MODIFICAR
        stock/precio/costo (crear/editar producto, confirmar una
        compra o venta). Fase N.

        Para solo mostrar datos (listados, buscadores) usa
        `disponibilidad_en` en su lugar: este método escribe en la
        base de datos (`get_or_create`) incluso cuando solo se quería
        leer, lo cual en una pantalla de solo lectura genera escrituras
        innecesarias en cada petición — con SQLite, eso puede
        bloquearse entre peticiones simultáneas (ej. al escribir rápido
        en un buscador) y sentirse como que la página no responde."""
        obj, _ = self.disponibilidad.get_or_create(empresa=empresa)
        return obj

    def disponibilidad_en(self, empresa):
        """Como `para_empresa`, pero de SOLO LECTURA: si `producto` no
        tiene todavía una fila `ProductoEmpresa` para `empresa`,
        devuelve un objeto con stock/precio en cero sin guardar nada en
        la base de datos. Usar en listados y buscadores (inventory.
        views.product_list, sales.views.product_search) — cualquier
        pantalla que solo necesita mostrar el dato, no comprometerse a
        que exista."""
        pe = self.disponibilidad.filter(empresa=empresa).first()
        if pe is not None:
            return pe
        return ProductoEmpresa(producto=self, empresa=empresa)

    def stock_bajo_en(self, empresa):
        """Igual que `stock_bajo`, pero sobre el stock real de
        `empresa` (ProductoEmpresa), no sobre el campo heredado. Solo
        lectura — no crea una disponibilidad si no existía."""
        pe = self.disponibilidad_en(empresa)
        return pe.stock <= pe.stock_minimo

    def compartir_con(self, empresas, usuario=None):
        """Crea (si no existen) las filas `ProductoEmpresa` para cada
        empresa en `empresas`, y en cascada asegura que la categoría de
        este producto también quede disponible ahí (Fase N, sección 4
        del plan: nunca dejar un producto compartido apuntando a una
        categoría que la empresa destino no pueda consultar). No borra
        ni desactiva disponibilidades de empresas que no estén en la
        lista — quitar acceso es una acción explícita aparte, no un
        efecto secundario de compartir con otras."""
        for empresa in empresas:
            ProductoEmpresa.objects.get_or_create(producto=self, empresa=empresa)
            self.categoria.asegurar_disponible_en(empresa)


class ProductoEmpresa(models.Model):
    """Disponibilidad + datos operativos de un `Product` por empresa
    (Fase N, ver tenants/PLAN_CATALOGO_MAESTRO_MULTIEMPRESA.md, sección
    1): stock, precio de compra/venta y costo promedio son
    independientes por empresa aunque el producto maestro sea el mismo
    — dos empresas que comparten el mismo `Product` pueden tener cada
    una su propio stock y sus propios precios."""

    producto = models.ForeignKey(Product, on_delete=models.CASCADE, related_name='disponibilidad')
    empresa = models.ForeignKey(
        'tenants.Empresa', on_delete=models.CASCADE, related_name='productos_disponibles',
    )
    activo = models.BooleanField('Activo en esta empresa', default=True)

    stock = models.DecimalField('Stock', default=0, max_digits=12, decimal_places=3, validators=[MinValueValidator(0)])
    stock_minimo = models.DecimalField('Stock mínimo', default=0, max_digits=12, decimal_places=3, validators=[MinValueValidator(0)])
    precio_compra = models.DecimalField('Precio de compra', max_digits=12, decimal_places=2, default=0)
    precio_venta = models.DecimalField('Precio de venta', max_digits=12, decimal_places=2, default=0)
    precio_detal = models.DecimalField('Precio detal', max_digits=12, decimal_places=2, null=True, blank=True)
    precio_mayorista = models.DecimalField('Precio mayorista', max_digits=12, decimal_places=2, null=True, blank=True)
    precio_personalizado = models.DecimalField('Precio personalizado', max_digits=12, decimal_places=2, null=True, blank=True)
    costo_promedio = models.DecimalField('Costo promedio', max_digits=12, decimal_places=2, default=0)

    # Módulo Tienda Online: la visibilidad es por empresa (no del maestro
    # `Product`) porque un producto compartido puede publicarse en la tienda
    # de una empresa y no en la de otra. No crea ni duplica productos ni
    # inventario: la tienda lee este mismo registro (stock y precio reales).
    visible_en_tienda = models.BooleanField(
        'Visible en tienda online', default=False, db_index=True,
        help_text=(
            'Si está activo, el producto puede aparecer en el catálogo público de '
            'la tienda online de esta empresa (siempre que tenga precio de venta '
            'y existencias). No afecta al inventario ni al POS.'
        ),
    )

    dias_entrega_bajo_pedido = models.PositiveSmallIntegerField(
        'Días de entrega estimados', null=True, blank=True,
        validators=[MinValueValidator(1), MaxValueValidator(365)],
        help_text='Días calendario. Vacío significa que la tienda requiere existencias.',
    )

    @property
    def bajo_pedido(self):
        return self.dias_entrega_bajo_pedido is not None

    fecha_habilitado = models.DateTimeField('Fecha de habilitación', auto_now_add=True)

    class Meta:
        verbose_name = 'Disponibilidad de producto por empresa'
        verbose_name_plural = 'Disponibilidad de productos por empresa'
        unique_together = [('producto', 'empresa')]

    def __str__(self):
        return f'{self.producto} → {self.empresa} (stock {self.stock})'

    @property
    def stock_bajo(self):
        return self.stock <= self.stock_minimo


class CargoAdicionalCompra(models.Model):
    """Cargo adicional (%) aplicado al comprar un producto (ej. flete,
    arancel, otro impuesto). Lista abierta: un producto puede tener
    cualquier cantidad de estos, cada uno con nombre y porcentaje libres
    (ver "Más cargos compras" en el formulario de producto).

    Vive como modelo aparte (no como campos fijos en `Product`) porque el
    número de cargos no tiene un límite conocido de antemano.
    """

    producto = models.ForeignKey(
        Product,
        on_delete=models.CASCADE,
        related_name='cargos_adicionales_compra',
        verbose_name='Producto',
    )
    nombre = models.CharField('Nombre del cargo', max_length=100)
    porcentaje = models.DecimalField('Porcentaje (%)', max_digits=5, decimal_places=2, default=0)

    class Meta:
        verbose_name = 'Cargo adicional de compra'
        verbose_name_plural = 'Cargos adicionales de compra'
        ordering = ['id']

    def __str__(self):
        return f'{self.nombre} ({self.porcentaje}%) - {self.producto.nombre}'


class TransferenciaInventario(models.Model):
    """Movimiento real de stock entre dos empresas (Fase Ñ, ver
    tenants/PLAN_CATALOGO_MAESTRO_MULTIEMPRESA.md, sección 3, ampliada en las
    fases 2 a 4 de sucursales): resta de `empresa_origen` y suma a
    `empresa_destino` — nunca "copia" stock sin trazabilidad.

    Ciclo de vida: nace PENDIENTE (el stock ya salió del origen y está "en
    tránsito"); el destino la confirma (COMPLETADA, el stock entra) o la
    rechaza, o el origen la cancela (CANCELADA, el stock vuelve al origen).
    Nace de una compra repartida (`compra_origen`) o de un traslado manual;
    las líneas de un mismo envío comparten `lote`.

    Origen y destino deben ser empresas distintas del mismo grupo (la
    matriz y sus sucursales). Todo se valida en
    `inventory.services` (`solicitar_traslado`, `confirmar_recepcion`,
    `rechazar_recepcion`, `cancelar_traslado` y sus variantes por lote),
    nunca basta con ocultar el formulario.
    """

    class Estado(models.TextChoices):
        PENDIENTE = 'pendiente', 'Pendiente'
        COMPLETADA = 'completada', 'Completada'
        CANCELADA = 'cancelada', 'Cancelada'

    producto = models.ForeignKey(Product, on_delete=models.PROTECT, related_name='transferencias')
    empresa_origen = models.ForeignKey(
        'tenants.Empresa', on_delete=models.PROTECT, related_name='transferencias_enviadas',
    )
    empresa_destino = models.ForeignKey(
        'tenants.Empresa', on_delete=models.PROTECT, related_name='transferencias_recibidas',
    )
    cantidad = models.DecimalField('Cantidad', max_digits=12, decimal_places=3, validators=[MinValueValidator(0)])
    costo_unitario = models.DecimalField('Costo unitario', max_digits=12, decimal_places=2)
    compra_origen = models.ForeignKey(
        'purchases.Compra', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='transferencias', verbose_name='Compra de origen',
    )
    usuario = models.ForeignKey(
        'accounts.CustomUser', on_delete=models.PROTECT, related_name='transferencias_realizadas',
        verbose_name='Usuario',
    )
    estado = models.CharField('Estado', max_length=12, choices=Estado.choices, default=Estado.COMPLETADA)
    observaciones = models.TextField('Observaciones', blank=True)
    fecha = models.DateTimeField('Fecha', auto_now_add=True)

    # --- Traslados con confirmación (Fase 2 de sucursales) ---
    # Un traslado PENDIENTE ya descontó el stock del origen ("en
    # tránsito"); no suma al destino hasta que la sucursal lo confirma.
    # Al rechazarlo o cancelarlo, el stock vuelve al origen.
    lote = models.UUIDField(
        'Lote', null=True, blank=True, db_index=True, editable=False,
        help_text=(
            'Agrupa las líneas de un mismo traslado manual (Fase 4) para poder '
            'confirmarlas, rechazarlas o cancelarlas todas juntas. Nulo en '
            'traslados anteriores a la fase 4.'
        ),
    )
    resuelta_por = models.ForeignKey(
        'accounts.CustomUser', on_delete=models.PROTECT, null=True, blank=True,
        related_name='transferencias_resueltas', verbose_name='Resuelta por',
        help_text='Quién confirmó, rechazó o canceló el traslado.',
    )
    fecha_resolucion = models.DateTimeField('Fecha de resolución', null=True, blank=True)
    motivo_rechazo = models.TextField('Motivo de rechazo/cancelación', blank=True)

    @property
    def lote_corto(self):
        """Código corto del lote para mostrar en pantalla (8 caracteres)."""
        return self.lote.hex[:8].upper() if self.lote else ''

    class Meta:
        verbose_name = 'Transferencia de inventario'
        verbose_name_plural = 'Transferencias de inventario'
        ordering = ['-fecha']

    def __str__(self):
        return f'{self.producto} · {self.empresa_origen} → {self.empresa_destino} ({self.cantidad})'


class ConteoFisico(models.Model):
    """Conteo físico de inventario de UNA empresa (general o por categoría).

    Ciclo de vida: nace ABIERTO (foto del stock del sistema en cada línea y
    bloqueo de facturación en esa empresa), el admin captura lo contado,
    puede mandar a recontar, y al APROBAR el stock de las líneas contadas
    pasa a lo contado (ver `inventory.services.aprobar_conteo`). También
    puede CANCELARSE sin tocar el stock. Solo puede haber un conteo abierto
    por empresa (restricción en la base de datos).
    """

    class Alcance(models.TextChoices):
        GENERAL = 'general', 'General'
        CATEGORIA = 'categoria', 'Por categoría'

    class Estado(models.TextChoices):
        ABIERTO = 'abierto', 'Abierto'
        APROBADO = 'aprobado', 'Aprobado'
        CANCELADO = 'cancelado', 'Cancelado'

    empresa = models.ForeignKey(
        'tenants.Empresa', on_delete=models.PROTECT, related_name='conteos_fisicos',
    )
    alcance = models.CharField('Alcance', max_length=10, choices=Alcance.choices, default=Alcance.GENERAL)
    categoria = models.ForeignKey(
        Category, on_delete=models.PROTECT, null=True, blank=True, related_name='conteos_fisicos',
        verbose_name='Categoría',
    )
    estado = models.CharField('Estado', max_length=10, choices=Estado.choices, default=Estado.ABIERTO)
    creado_por = models.ForeignKey(
        'accounts.CustomUser', on_delete=models.PROTECT, related_name='conteos_iniciados',
    )
    fecha_inicio = models.DateTimeField('Inicio', auto_now_add=True)
    resuelto_por = models.ForeignKey(
        'accounts.CustomUser', on_delete=models.PROTECT, null=True, blank=True,
        related_name='conteos_resueltos', help_text='Quién aprobó o canceló el conteo.',
    )
    fecha_cierre = models.DateTimeField('Cierre', null=True, blank=True)
    observaciones = models.TextField('Observaciones', blank=True)

    class Meta:
        verbose_name = 'Conteo físico'
        verbose_name_plural = 'Conteos físicos'
        ordering = ['-fecha_inicio', '-id']
        constraints = [
            models.UniqueConstraint(
                fields=['empresa'], condition=models.Q(estado='abierto'),
                name='inventory_un_conteo_abierto_por_empresa',
            ),
        ]

    def __str__(self):
        return f'Conteo #{self.pk} · {self.empresa} ({self.get_estado_display()})'

    @property
    def descripcion_alcance(self):
        if self.alcance == self.Alcance.CATEGORIA and self.categoria_id:
            return f'Categoría: {self.categoria.nombre}'
        return 'General'


class ConteoFisicoLinea(models.Model):
    """Una línea (producto) de un `ConteoFisico`. `stock_sistema` es la foto
    del stock de la empresa al iniciar; `cantidad_contada` queda nula
    mientras no se cuente (o mientras esté en reconteo). `diferencia`,
    `valor_diferencia` y `cuenta_destino` se fijan al aprobar."""

    CUENTA_FALTANTE = 'Pérdida de inventario (faltante)'
    CUENTA_SOBRANTE = 'Sobrante de inventario'

    conteo = models.ForeignKey(ConteoFisico, on_delete=models.CASCADE, related_name='lineas')
    producto = models.ForeignKey(Product, on_delete=models.PROTECT, related_name='lineas_conteo')
    stock_sistema = models.DecimalField('Stock del sistema (al iniciar)', max_digits=12, decimal_places=3, validators=[MinValueValidator(0)])
    cantidad_contada = models.DecimalField('Cantidad contada', null=True, blank=True, max_digits=12, decimal_places=3, validators=[MinValueValidator(0)])
    cantidad_anterior = models.DecimalField('Conteo anterior (reconteo)', null=True, blank=True, max_digits=12, decimal_places=3, validators=[MinValueValidator(0)])
    en_reconteo = models.BooleanField('En reconteo', default=False)
    costo_unitario = models.DecimalField('Costo unitario', max_digits=12, decimal_places=2, default=0)
    diferencia = models.DecimalField('Diferencia aplicada', default=0, max_digits=12, decimal_places=3)
    valor_diferencia = models.DecimalField('Valor de la diferencia', max_digits=14, decimal_places=2, default=0)
    cuenta_destino = models.CharField('Cuenta destino', max_length=60, blank=True)

    class Meta:
        verbose_name = 'Línea de conteo físico'
        verbose_name_plural = 'Líneas de conteo físico'
        ordering = ['producto__nombre', 'id']
        unique_together = [('conteo', 'producto')]

    def __str__(self):
        return f'{self.producto} · sistema {self.stock_sistema} · contado {self.cantidad_contada}'

    @property
    def diferencia_actual(self):
        """contado − sistema (None si todavía no se cuenta)."""
        if self.cantidad_contada is None:
            return None
        return self.cantidad_contada - self.stock_sistema


# ---------------------------------------------------------------------------
# Ajustes de inventario + historial de movimientos (kardex)
#
# `MovimientoInventario` es el historial auditable: UNA fila por cada cambio
# de stock de un producto en una empresa (ajustes, compras, ventas,
# anulaciones, traslados, conteo físico…). Es de solo inserción: no se
# edita ni se borra (ni desde el ORM ni desde el admin); un error se
# corrige con un movimiento nuevo, nunca reescribiendo el anterior.
# `AjusteInventario` es el documento del ajuste manual (quién, cuándo,
# por qué) y queda enlazado a su movimiento.
# ---------------------------------------------------------------------------

class RegistroInmutableError(Exception):
    """Se intentó modificar o borrar un registro histórico."""


class _SoloInsercionQuerySet(models.QuerySet):
    def update(self, **kwargs):
        raise RegistroInmutableError('Los registros históricos de inventario no se pueden modificar.')

    def delete(self):
        raise RegistroInmutableError('Los registros históricos de inventario no se pueden eliminar.')

    def bulk_update(self, *args, **kwargs):
        raise RegistroInmutableError('Los registros históricos de inventario no se pueden modificar.')


class _InmutableModel(models.Model):
    objects = _SoloInsercionQuerySet.as_manager()

    class Meta:
        abstract = True

    def save(self, *args, **kwargs):
        if self.pk is not None and not self._state.adding:
            raise RegistroInmutableError('Los registros históricos de inventario no se pueden modificar.')
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise RegistroInmutableError('Los registros históricos de inventario no se pueden eliminar.')


class AjusteInventario(_InmutableModel):
    """Ajuste manual de existencias de UN producto en UNA empresa/sucursal.

    - ENTRADA: ingresa mercancía con costo (recalcula el costo promedio).
    - SALIDA: egresa mercancía (daño, uso interno, devolución a proveedor…).
    - AUMENTO / DISMINUCION: suma o resta unidades sin tocar el costo.
    - CORRECCION: deja el stock exactamente en `cantidad` (el valor real).
    `stock_anterior` y `stock_posterior` quedan congelados al momento del ajuste.
    """

    class Tipo(models.TextChoices):
        ENTRADA = 'entrada', 'Entrada de mercancía'
        SALIDA = 'salida', 'Salida de mercancía'
        AUMENTO = 'aumento', 'Aumento de existencias'
        DISMINUCION = 'disminucion', 'Disminución de existencias'
        CORRECCION = 'correccion', 'Corrección de existencias'

    class Motivo(models.TextChoices):
        SALDO_INICIAL = 'saldo_inicial', 'Saldo inicial'
        DEVOLUCION_CLIENTE = 'devolucion_cliente', 'Devolución de cliente'
        DEVOLUCION_PROVEEDOR = 'devolucion_proveedor', 'Devolución a proveedor'
        SOBRANTE = 'sobrante', 'Sobrante / hallazgo'
        FALTANTE = 'faltante', 'Faltante'
        DANO = 'dano', 'Daño o avería'
        VENCIMIENTO = 'vencimiento', 'Vencimiento / merma'
        PERDIDA = 'perdida', 'Pérdida o robo'
        USO_INTERNO = 'uso_interno', 'Uso interno'
        MUESTRA = 'muestra', 'Muestra u obsequio'
        ERROR_REGISTRO = 'error_registro', 'Error de registro'
        CONTEO = 'conteo', 'Diferencia en conteo'
        OTRO = 'otro', 'Otro (explicar en observaciones)'

    empresa = models.ForeignKey('tenants.Empresa', on_delete=models.PROTECT, related_name='ajustes_inventario')
    numero = models.PositiveIntegerField('Número', help_text='Consecutivo por empresa.')
    producto = models.ForeignKey(Product, on_delete=models.PROTECT, related_name='ajustes')
    bodega = models.ForeignKey(
        'Bodega', on_delete=models.PROTECT, null=True, blank=True, related_name='ajustes',
        help_text='Bodega afectada. Los stock anterior/posterior son los de esa bodega.',
    )
    tipo = models.CharField('Tipo', max_length=12, choices=Tipo.choices)
    motivo = models.CharField('Motivo', max_length=24, choices=Motivo.choices)
    cantidad = models.DecimalField(
        'Cantidad', help_text='Unidades del ajuste; en una corrección, el stock real resultante.',
        max_digits=12, decimal_places=3, validators=[MinValueValidator(0)],
    )
    stock_anterior = models.DecimalField('Stock anterior', max_digits=12, decimal_places=3)
    stock_posterior = models.DecimalField('Stock posterior', max_digits=12, decimal_places=3)
    costo_unitario = models.DecimalField('Costo unitario', max_digits=12, decimal_places=2, default=0)
    observaciones = models.TextField('Observaciones', blank=True)
    usuario = models.ForeignKey('accounts.CustomUser', on_delete=models.PROTECT, related_name='ajustes_inventario')
    fecha = models.DateTimeField('Fecha', auto_now_add=True)
    referencia = models.CharField(
        'Referencia', max_length=40, blank=True,
        help_text='Token único del formulario: evita registrar dos veces el mismo envío.',
    )

    class Meta:
        verbose_name = 'Ajuste de inventario'
        verbose_name_plural = 'Ajustes de inventario'
        ordering = ['-fecha', '-id']
        constraints = [
            models.UniqueConstraint(fields=['empresa', 'numero'], name='unico_numero_ajuste_por_empresa'),
            models.UniqueConstraint(
                fields=['empresa', 'referencia'], condition=~models.Q(referencia=''),
                name='unico_ajuste_por_referencia',
            ),
        ]
        indexes = [models.Index(fields=['empresa', '-fecha'], name='ajuste_inv_empresa_fecha_idx')]

    @property
    def codigo(self):
        return f'AJ-{self.numero:05d}'

    @property
    def diferencia(self):
        return self.stock_posterior - self.stock_anterior

    def __str__(self):
        return f'{self.codigo} · {self.get_tipo_display()} · {self.producto}'


class MovimientoInventario(_InmutableModel):
    """Una fila del historial (kardex) por cada cambio de stock."""

    class Origen(models.TextChoices):
        AJUSTE = 'ajuste', 'Ajuste de inventario'
        COMPRA = 'compra', 'Compra'
        VENTA = 'venta', 'Venta'
        CONSUMO_RECETA = 'consumo_receta', 'Consumo por receta'
        REVERSA_RECETA = 'reversa_receta', 'Reversa de consumo'
        ANULACION_VENTA = 'anulacion_venta', 'Anulación de venta (devolución)'
        NOTA_CREDITO = 'nota_credito', 'Devolución por nota crédito'
        TRASLADO_SALIDA = 'traslado_salida', 'Traslado enviado'
        TRASLADO_ENTRADA = 'traslado_entrada', 'Traslado recibido'
        TRASLADO_REINTEGRO = 'traslado_reintegro', 'Traslado rechazado/cancelado'
        CONTEO = 'conteo', 'Conteo físico'
        TIENDA = 'tienda', 'Pedido de tienda online'
        TIENDA_DEVOLUCION = 'tienda_devolucion', 'Pedido de tienda cancelado'
        PRODUCTO = 'producto', 'Edición / importación de producto'
        TRASLADO_BODEGA = 'traslado_bodega', 'Traslado entre bodegas'
        SALDO_INICIAL = 'saldo_inicial', 'Saldo inicial / conciliación del Kardex'

    empresa = models.ForeignKey('tenants.Empresa', on_delete=models.PROTECT, related_name='movimientos_inventario')
    producto = models.ForeignKey(Product, on_delete=models.PROTECT, related_name='movimientos')
    origen = models.CharField('Origen', max_length=20, choices=Origen.choices)
    bodega = models.ForeignKey(
        'Bodega', on_delete=models.PROTECT, null=True, blank=True, related_name='movimientos',
        help_text='Bodega afectada (vacío en movimientos anteriores a las bodegas).',
    )
    bodega_stock_anterior = models.DecimalField('Stock anterior en la bodega', null=True, blank=True, max_digits=12, decimal_places=3)
    bodega_stock_posterior = models.DecimalField('Stock nuevo en la bodega', null=True, blank=True, max_digits=12, decimal_places=3)
    cantidad = models.DecimalField('Cantidad', help_text='Con signo: positivo entra, negativo sale.', max_digits=12, decimal_places=3)
    stock_anterior = models.DecimalField('Stock anterior', max_digits=12, decimal_places=3)
    stock_posterior = models.DecimalField('Stock posterior', max_digits=12, decimal_places=3)
    costo_unitario = models.DecimalField('Costo unitario', max_digits=12, decimal_places=2, default=0)
    documento = models.CharField('Documento', max_length=60, blank=True, help_text='Ej.: AJ-00001, factura, compra.')
    detalle = models.CharField('Detalle', max_length=255, blank=True)
    usuario = models.ForeignKey(
        'accounts.CustomUser', on_delete=models.PROTECT, null=True, blank=True, related_name='movimientos_inventario',
    )
    ajuste = models.OneToOneField(
        AjusteInventario, on_delete=models.PROTECT, null=True, blank=True, related_name='movimiento',
    )
    fecha = models.DateTimeField('Fecha', auto_now_add=True)
    clave = models.CharField(
        'Clave', max_length=80, blank=True,
        help_text='Identifica el hecho que lo originó; impide registrarlo dos veces.',
    )
    costo_promedio_posterior = models.DecimalField(
        'Costo promedio posterior', max_digits=12, decimal_places=2, null=True, blank=True,
        help_text='Costo promedio del producto justo después del movimiento (histórico exacto para el Kardex). '
                  'Vacío en movimientos anteriores a esta columna: el Kardex lo reconstruye.',
    )

    class Meta:
        verbose_name = 'Movimiento de inventario'
        verbose_name_plural = 'Movimientos de inventario'
        ordering = ['-fecha', '-id']
        constraints = [
            models.UniqueConstraint(
                fields=['empresa', 'clave'], condition=~models.Q(clave=''),
                name='unico_movimiento_inventario_por_clave',
            ),
        ]
        indexes = [
            models.Index(fields=['empresa', '-fecha'], name='mov_inv_empresa_fecha_idx'),
            models.Index(fields=['empresa', 'producto', '-fecha'], name='mov_inv_empresa_prod_idx'),
            models.Index(fields=['empresa', 'bodega', '-fecha'], name='mov_inv_empresa_bod_idx'),
        ]

    @property
    def es_entrada(self):
        return self.cantidad > 0

    def __str__(self):
        return f'{self.get_origen_display()} · {self.producto} · {Decimal(self.cantidad).normalize():+f}'


# ---------------------------------------------------------------------------
# Bodegas
#
# El stock TOTAL de un producto en una empresa/sucursal sigue viviendo en
# `ProductoEmpresa.stock` (así compras, ventas, POS, reportes y tienda siguen
# funcionando igual). `ExistenciaBodega` reparte ese total entre las bodegas
# de la empresa y se mantiene SIEMPRE cuadrado con él:
#   suma(ExistenciaBodega.stock del producto) == ProductoEmpresa.stock
# Esa cuadratura la garantiza `inventory.bodegas` (se aplica al registrar cada
# movimiento y se autocorrige si algún flujo antiguo tocó solo el total).
# ---------------------------------------------------------------------------

class Bodega(models.Model):
    empresa = models.ForeignKey('tenants.Empresa', on_delete=models.PROTECT, related_name='bodegas')
    codigo = models.CharField('Código', max_length=20)
    nombre = models.CharField('Nombre', max_length=100)
    direccion = models.CharField('Dirección / ubicación', max_length=200, blank=True)
    observaciones = models.TextField('Observaciones', blank=True)
    activa = models.BooleanField('Activa', default=True)
    es_principal = models.BooleanField(
        'Principal', default=False,
        help_text='Recibe por defecto las entradas (compras, ajustes) y es la primera de la que sale la venta.',
    )
    creada_por = models.ForeignKey(
        'accounts.CustomUser', on_delete=models.SET_NULL, null=True, blank=True, related_name='+',
    )
    creada = models.DateTimeField(auto_now_add=True)
    actualizada = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Bodega'
        verbose_name_plural = 'Bodegas'
        ordering = ['-es_principal', 'nombre']
        constraints = [
            models.UniqueConstraint(fields=['empresa', 'codigo'], name='unico_codigo_bodega_por_empresa'),
            models.UniqueConstraint(fields=['empresa', 'nombre'], name='unico_nombre_bodega_por_empresa'),
            models.UniqueConstraint(
                fields=['empresa'], condition=models.Q(es_principal=True),
                name='unica_bodega_principal_por_empresa',
            ),
        ]

    def __str__(self):
        return f'{self.nombre}' + (' (principal)' if self.es_principal else '')


class ExistenciaBodega(models.Model):
    """Unidades de un producto en una bodega. Su existencia como fila equivale a
    "producto asignado a la bodega" (puede estar en 0)."""

    empresa = models.ForeignKey('tenants.Empresa', on_delete=models.PROTECT, related_name='existencias_bodega')
    bodega = models.ForeignKey(Bodega, on_delete=models.PROTECT, related_name='existencias')
    producto = models.ForeignKey(Product, on_delete=models.PROTECT, related_name='existencias_bodega')
    stock = models.DecimalField('Stock', default=0, max_digits=12, decimal_places=3, validators=[MinValueValidator(0)])
    actualizado = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Existencia por bodega'
        verbose_name_plural = 'Existencias por bodega'
        constraints = [
            models.UniqueConstraint(fields=['bodega', 'producto'], name='unica_existencia_por_bodega_y_producto'),
        ]
        indexes = [models.Index(fields=['empresa', 'producto'], name='exist_bod_empresa_prod_idx')]

    def __str__(self):
        return f'{self.producto} · {self.bodega}: {self.stock}'


class TrasladoBodega(_InmutableModel):
    """Documento de un traslado entre dos bodegas de la MISMA empresa. Es
    inmediato (no hay "en tránsito") y no cambia el stock total de la empresa."""

    empresa = models.ForeignKey('tenants.Empresa', on_delete=models.PROTECT, related_name='traslados_bodega')
    numero = models.PositiveIntegerField('Número')
    producto = models.ForeignKey(Product, on_delete=models.PROTECT, related_name='traslados_bodega')
    origen = models.ForeignKey(Bodega, on_delete=models.PROTECT, related_name='traslados_salida')
    destino = models.ForeignKey(Bodega, on_delete=models.PROTECT, related_name='traslados_entrada')
    cantidad = models.DecimalField('Cantidad', max_digits=12, decimal_places=3, validators=[MinValueValidator(0)])
    observaciones = models.TextField('Observaciones', blank=True)
    usuario = models.ForeignKey('accounts.CustomUser', on_delete=models.PROTECT, related_name='traslados_bodega')
    fecha = models.DateTimeField(auto_now_add=True)
    referencia = models.CharField('Referencia', max_length=40, blank=True)

    class Meta:
        verbose_name = 'Traslado entre bodegas'
        verbose_name_plural = 'Traslados entre bodegas'
        ordering = ['-fecha', '-id']
        constraints = [
            models.UniqueConstraint(fields=['empresa', 'numero'], name='unico_numero_traslado_bodega'),
            models.UniqueConstraint(
                fields=['empresa', 'referencia'], condition=~models.Q(referencia=''),
                name='unico_traslado_bodega_por_referencia',
            ),
        ]

    @property
    def codigo(self):
        return f'TB-{self.numero:05d}'

    def __str__(self):
        return f'{self.codigo} · {self.producto} · {self.origen} → {self.destino}'


class ConfiguracionInventario(models.Model):
    empresa = models.OneToOneField(
        'tenants.Empresa', on_delete=models.CASCADE, related_name='configuracion_inventario',
    )
    piso_ajuste = models.PositiveIntegerField(default=1)
    piso_traslado = models.PositiveIntegerField(default=1)

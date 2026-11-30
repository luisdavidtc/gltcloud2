"""
Modelos de la app purchases (Compras) — Fase 1 del módulo (ver diseño
acordado en conversación: modelos y migraciones únicamente, sin vistas
todavía).

Define la compra a proveedores (`Compra`), sus líneas de detalle
(`ItemCompra`), la cuenta por pagar que genera una compra a crédito
(`CuentaPorPagar`) y sus documentos adjuntos (`AdjuntoCompra`: PDF o
imagen de la factura del proveedor).

Arquitectura: esta app es independiente de `inventory`/`providers`/
`cashregister` en el sentido en que ninguna de esas apps depende de
`purchases` (solo al revés, igual que `sales` depende de `clients` e
`inventory` sin que estas dependan de `sales`). `Compra` depende de
`Proveedor` (`providers`) y `Product` (`inventory`); `CuentaPorPagar`
depende de `Compra`. El enganche con Caja se hace en sentido contrario
-un campo `CashMovement.compra_relacionada` agregado en una migración
propia de `cashregister`- para no invertir la dependencia entre apps.

La actualización de stock/costo promedio NO vive aquí: vive en
`inventory.services.registrar_entrada_inventario` (servicio
reutilizable, para que Compras -y cualquier flujo futuro: ajustes,
devoluciones- lo use sin duplicar la fórmula ni tocar `Product` a mano
desde una vista o desde este modelo).

La orquestación transaccional de "confirmar una compra" (Compra +
Inventario + Caja + Cuenta por pagar, todo en un único
`transaction.atomic()`) tampoco vive aquí: es lógica de servicio, no de
modelo, y se implementa en `purchases.services` en la Fase 2, una vez
exista la vista que la dispara. Este archivo solo define la forma de
los datos.

Orden de compra y Recepción de mercancía se agregaron después (ver al final de
este archivo y `purchases.ordenes`). No incluye todavía: Devoluciones, Costos de
importación, múltiples bodegas, FIFO, lotes/series, registro de abonos
a cuentas por pagar.
"""

from decimal import Decimal, ROUND_HALF_UP

import uuid

from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models

from inventory.models import Product
from providers.models import Proveedor

IVA_POR_DEFECTO = Decimal('19.00')


class Compra(models.Model):
    """Compra a un proveedor.

    Sigue el mismo patrón que `sales.Sale` (cabecera + líneas,
    `recalcular()` a partir de los ítems, integración explícita con
    Caja y Cuentas por pagar invocada desde el servicio de
    confirmación en la Fase 2 — nunca por señales, mismo criterio ya
    usado en todo el proyecto para operaciones sensibles).
    """

    class Estado(models.TextChoices):
        """Solo 3 estados en esta versión.

        Preparado para crecer sin romper nada: una futura "Orden de
        compra" o "Recepción de mercancía" (fuera de alcance de esta
        fase) se modelará como un documento propio que *genera* una
        Compra en BORRADOR o CONFIRMADA al recibirse — no como estados
        adicionales aquí — así que este enum no necesita anticipar
        esos flujos todavía.
        """
        BORRADOR = 'borrador', 'Borrador'
        APERTURA = 'apertura', 'Saldo inicial'
        CONFIRMADA = 'confirmada', 'Confirmada'
        ANULADA = 'anulada', 'Anulada'

    class FormaPago(models.TextChoices):
        CONTADO = 'contado', 'Contado'
        CREDITO = 'credito', 'Crédito'

    class EstadoPago(models.TextChoices):
        """Solo aplica cuando `forma_pago=CREDITO` (en CONTADO la compra
        queda pagada de inmediato vía el movimiento de caja, ver
        `purchases.services` en Fase 2). PARCIAL queda listo para
        cuando se implemente el registro de abonos (fuera de alcance
        de esta fase); por ahora solo se usan PENDIENTE y PAGADA.
        """
        PENDIENTE = 'pendiente', 'Pendiente'
        PARCIAL = 'parcial', 'Pago parcial'
        PAGADA = 'pagada', 'Pagada'

    empresa = models.ForeignKey(
        'tenants.Empresa',
        on_delete=models.CASCADE,
        related_name='compras',
        verbose_name='Empresa',
    )
    proveedor = models.ForeignKey(
        Proveedor,
        on_delete=models.PROTECT,
        related_name='compras',
        verbose_name='Proveedor',
    )
    creado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name='compras_creadas',
        verbose_name='Creado por',
        null=True,
        blank=True,
    )
    sesion_caja = models.ForeignKey(
        'cashregister.CashSession',
        on_delete=models.PROTECT,
        related_name='compras_registradas',
        verbose_name='Sesión de caja',
        null=True,
        blank=True,
        help_text=(
            'Sesión de caja abierta a la que queda asociada esta compra al '
            'confirmarse, solo si forma_pago=CONTADO (mismo patrón que '
            'Sale.sesion_caja). Nula en compras a crédito o en borrador.'
        ),
    )
    fecha = models.DateTimeField('Fecha', auto_now_add=True)
    fecha_confirmacion = models.DateTimeField('Fecha de confirmación', null=True, blank=True)
    fecha_documento = models.DateField('Fecha del documento', null=True, blank=True)
    vencimiento_documento = models.DateField('Vencimiento', null=True, blank=True)
    fecha_anulacion = models.DateTimeField(null=True, blank=True)
    motivo_anulacion = models.CharField(max_length=255, blank=True)
    anulado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    referencia_operacion = models.UUIDField(null=True, blank=True, editable=False)
    tipo_documento = models.CharField('Tipo de documento', max_length=16, default='factura',
        choices=(('factura', 'Factura de compra'), ('equivalente', 'Documento equivalente'),
                 ('remision', 'Remisión'), ('otro', 'Otro documento')))

    numero_factura_proveedor = models.CharField(
        'N.º de factura del proveedor', max_length=50, blank=True,
        help_text='Número de factura o remisión que trae el proveedor (dato externo, no un consecutivo interno).',
    )

    estado = models.CharField(
        'Estado', max_length=20, choices=Estado.choices, default=Estado.BORRADOR, db_index=True,
    )
    bodega = models.ForeignKey(
        'inventory.Bodega', on_delete=models.PROTECT, null=True, blank=True, related_name='compras',
        verbose_name='Bodega de destino',
        help_text='Vacío = bodega principal de la empresa.',
    )
    forma_pago = models.CharField(
        'Forma de pago', max_length=10, choices=FormaPago.choices, default=FormaPago.CONTADO,
    )
    estado_pago = models.CharField(
        'Estado de pago', max_length=10, choices=EstadoPago.choices, default=EstadoPago.PENDIENTE,
    )
    metodo_pago = models.ForeignKey(
        'company.PaymentMethod', on_delete=models.PROTECT, null=True, blank=True,
        related_name='compras', verbose_name='Pagada con',
        help_text=(
            'Solo para compras de contado: método (banco, CAJA MAYOR…) del que sale el dinero. '
            'Vacío o Efectivo = caja del día, como siempre.'
        ),
    )

    subtotal = models.DecimalField('Subtotal', max_digits=14, decimal_places=2, default=0)
    descuento_porcentaje = models.DecimalField('Descuento (%)', max_digits=5, decimal_places=2, default=0)
    descuento_valor = models.DecimalField('Descuento ($)', max_digits=14, decimal_places=2, default=0)
    iva_porcentaje = models.DecimalField('IVA (%)', max_digits=5, decimal_places=2, default=IVA_POR_DEFECTO)
    iva_valor = models.DecimalField('IVA ($)', max_digits=14, decimal_places=2, default=0)
    otros_impuestos = models.DecimalField('Otros impuestos', max_digits=14, decimal_places=2, default=0)
    total = models.DecimalField('Total', max_digits=14, decimal_places=2, default=0)

    observaciones = models.TextField('Observaciones', blank=True)

    costos_incluyen_iva = models.BooleanField(default=False)

    @property
    def base_gravable(self):
        return self.total - self.iva_valor - self.otros_impuestos

    @property
    def factor_iva(self):
        return 1 + self.iva_porcentaje / Decimal('100')

    @property
    def paga_con_cuenta(self):
        """True si es de contado y se paga con un método que lleva saldo
        (banco, CAJA MAYOR, ADDI…): el dinero sale de ese saldo y no de la
        caja del día. Sin método, o con Efectivo, sigue el flujo de caja
        de siempre."""
        return (
            self.forma_pago == self.FormaPago.CONTADO
            and self.metodo_pago_id is not None
            and not self.metodo_pago.afecta_caja
        )

    class Meta:
        verbose_name = 'Compra'
        verbose_name_plural = 'Compras'
        ordering = ['-fecha']
        constraints = [
            models.UniqueConstraint(fields=['empresa', 'referencia_operacion'], name='compras_referencia_operacion_unica'),
        ]

    def __str__(self):
        return f'{self.numero} - {self.proveedor}'

    @property
    def numero(self):
        """Identificador interno formateado (uso dentro del ERP, no es un
        consecutivo fiscal — mismo criterio que `Sale.numero`)."""
        if not self.pk:
            return 'C-(sin guardar)'
        return f'C-{self.pk:05d}'

    def recalcular(self, guardar=True):
        """Recalcula subtotal/descuento/IVA/total a partir de los ítems.

        Extrae el IVA cuando los costos lo incluyen. Las compras históricas
        y las generadas desde recepción conservan los costos sin IVA.
        """
        items = list(self.items.order_by('pk'))
        subtotal = sum((it.subtotal for it in items), Decimal('0'))

        if self.descuento_porcentaje and self.descuento_porcentaje > 0:
            descuento_valor = subtotal * self.descuento_porcentaje / Decimal('100')
        else:
            descuento_valor = self.descuento_valor or Decimal('0')
        centavo = Decimal('0.01')
        if self.costos_incluyen_iva:
            descuento_valor = descuento_valor.quantize(centavo, rounding=ROUND_HALF_UP)
        else:
            descuento_valor = descuento_valor.quantize(centavo)
        descuento_valor = min(descuento_valor, subtotal)

        importe = subtotal - descuento_valor
        otros_impuestos = Decimal('0')
        if any(item.iva_porcentaje is not None or item.otro_impuesto_porcentaje for item in items):
            iva_valor = Decimal('0')
            for item, valor in self.importes_lineas(items, subtotal, importe):
                iva, otro = item.impuestos(self, valor)
                iva_valor += iva
                otros_impuestos += otro
            total = importe if self.costos_incluyen_iva else importe + iva_valor + otros_impuestos
        elif self.costos_incluyen_iva:
            total = importe
            base_gravable = (total / self.factor_iva).quantize(centavo, rounding=ROUND_HALF_UP)
            iva_valor = total - base_gravable
        else:
            iva_valor = (importe * self.iva_porcentaje / Decimal('100')).quantize(centavo)
            total = importe + iva_valor

        self.subtotal = subtotal.quantize(Decimal('0.01'))
        self.descuento_valor = descuento_valor
        self.iva_valor = iva_valor
        self.otros_impuestos = otros_impuestos
        self.total = total
        if guardar:
            self.save(update_fields=['subtotal', 'descuento_valor', 'iva_valor', 'otros_impuestos', 'total'])

    def importes_lineas(self, items, subtotal, neto):
        acumulado = asignado = Decimal('0')
        for item in items:
            acumulado += item.subtotal
            nuevo = (acumulado * neto / subtotal).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP) if subtotal else Decimal('0')
            yield item, nuevo - asignado
            asignado = nuevo


class ItemCompra(models.Model):
    """Línea de detalle de una compra."""

    compra = models.ForeignKey(
        Compra, on_delete=models.CASCADE, related_name='items', verbose_name='Compra',
    )
    producto = models.ForeignKey(
        Product, on_delete=models.PROTECT, related_name='compras_items', verbose_name='Producto',
    )
    cantidad = models.DecimalField('Cantidad', default=1, max_digits=12, decimal_places=3, validators=[MinValueValidator(0)])
    confianza_ocr = models.PositiveSmallIntegerField(null=True, blank=True)
    costo_unitario = models.DecimalField('Costo unitario', max_digits=12, decimal_places=2, default=0)
    descuento = models.DecimalField('Descuento ($)', max_digits=12, decimal_places=2, default=0)
    subtotal = models.DecimalField('Subtotal', max_digits=14, decimal_places=2, default=0)
    iva_porcentaje = models.DecimalField('IVA (%)', max_digits=5, decimal_places=2, null=True, blank=True)
    otro_impuesto_porcentaje = models.DecimalField('Otro impuesto (%)', max_digits=5, decimal_places=2, default=0)
    es_activo_fijo = models.BooleanField('Registrar como activo fijo', default=False)
    es_gasto = models.BooleanField(default=False)
    categoria_activo = models.ForeignKey('activos.Categoria', on_delete=models.PROTECT, null=True, blank=True)
    serie_activo = models.CharField(max_length=100, blank=True)
    ubicacion_activo = models.CharField(max_length=150, blank=True)
    responsable_activo = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True)
    costo_promedio_anterior = models.DecimalField(max_digits=12, decimal_places=2, null=True, editable=False)
    costo_compra_anterior = models.DecimalField(max_digits=12, decimal_places=2, null=True, editable=False)

    class Meta:
        verbose_name = 'Ítem de compra'
        verbose_name_plural = 'Ítems de compra'

    def __str__(self):
        return f'{self.cantidad} x {self.producto.nombre}'

    @property
    def mueve_inventario(self):
        return self.producto.inventariable and not (self.es_activo_fijo or self.es_gasto)

    def costo_unitario_sin_iva(self, compra):
        if compra.costos_incluyen_iva:
            iva, _ = self.impuestos(compra, self.costo_unitario)
            return self.costo_unitario - iva
        return (self.costo_unitario * (1 + self.otro_impuesto_porcentaje / 100)).quantize(
            Decimal('0.01'), rounding=ROUND_HALF_UP,
        )

    def impuestos(self, compra, valor):
        iva = self.iva_porcentaje if self.iva_porcentaje is not None else compra.iva_porcentaje
        otro = self.otro_impuesto_porcentaje
        base = valor / (1 + (iva + otro) / 100) if compra.costos_incluyen_iva else valor
        centavo = Decimal('0.01')
        otro_valor = (base * otro / 100).quantize(centavo, rounding=ROUND_HALF_UP)
        if compra.costos_incluyen_iva and iva:
            impuestos = valor - base.quantize(centavo, rounding=ROUND_HALF_UP)
            otro_valor = min(impuestos, otro_valor)
            iva_valor = impuestos - otro_valor
        else:
            iva_valor = (base * iva / 100).quantize(centavo, rounding=ROUND_HALF_UP)
        return iva_valor, otro_valor

    def calcular_subtotal(self):
        bruto = self.costo_unitario * self.cantidad
        self.subtotal = (bruto - (self.descuento or Decimal('0'))).quantize(Decimal('0.01'))
        return self.subtotal

    def save(self, *args, **kwargs):
        self.calcular_subtotal()
        super().save(*args, **kwargs)


class ActivoFijoCompra(models.Model):
    item = models.OneToOneField(ItemCompra, on_delete=models.PROTECT, related_name='activo_fijo')
    empresa = models.ForeignKey('tenants.Empresa', on_delete=models.PROTECT)
    fecha_adquisicion = models.DateField()
    cantidad = models.DecimalField(max_digits=12, decimal_places=3)
    costo_adquisicion = models.DecimalField(max_digits=14, decimal_places=2)
    registrado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True)

    class Meta:
        ordering = ['-fecha_adquisicion', '-pk']
        verbose_name = 'Activo fijo adquirido'
        verbose_name_plural = 'Activos fijos adquiridos'


class CuentaPorPagar(models.Model):
    """Deuda generada por una `Compra` a crédito.

    v1: solo registra el saldo pendiente de la compra completa, sin un
    modelo de abonos todavía (fuera de alcance de esta fase) —
    `saldo_pendiente` queda listo para que un futuro
    `AbonoCuentaPorPagar` lo vaya descontando; hoy el servicio de
    confirmación (Fase 2) solo la crea en PENDIENTE, y quien registre
    el pago completo más adelante la pasará a PAGADA.
    """

    class Estado(models.TextChoices):
        PENDIENTE = 'pendiente', 'Pendiente'
        PARCIAL = 'parcial', 'Pago parcial'
        PAGADA = 'pagada', 'Pagada'
        ANULADA = 'anulada', 'Anulada'

    compra = models.OneToOneField(
        Compra, on_delete=models.PROTECT, related_name='cuenta_por_pagar', verbose_name='Compra',
    )
    fecha_vencimiento = models.DateField('Fecha de vencimiento', null=True, blank=True)
    valor_total = models.DecimalField('Valor total', max_digits=14, decimal_places=2, default=0)
    saldo_pendiente = models.DecimalField('Saldo pendiente', max_digits=14, decimal_places=2, default=0)
    estado = models.CharField(
        'Estado', max_length=10, choices=Estado.choices, default=Estado.PENDIENTE, db_index=True,
    )
    fecha_creacion = models.DateTimeField('Fecha de creación', auto_now_add=True)

    class Meta:
        verbose_name = 'Cuenta por pagar'
        verbose_name_plural = 'Cuentas por pagar'
        ordering = ['fecha_vencimiento']

    def __str__(self):
        return f'CxP {self.compra.numero} - {self.compra.proveedor}'


class AdjuntoCompra(models.Model):
    """Documento adjunto de una compra (PDF o imagen de la factura del
    proveedor)."""

    class Tipo(models.TextChoices):
        PDF = 'pdf', 'PDF'
        IMAGEN = 'imagen', 'Imagen'

    compra = models.ForeignKey(
        Compra, on_delete=models.CASCADE, related_name='adjuntos', verbose_name='Compra',
    )
    archivo = models.FileField('Archivo', upload_to='compras/adjuntos/%Y/%m/')
    tipo = models.CharField('Tipo', max_length=10, choices=Tipo.choices, default=Tipo.PDF)
    subido_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, related_name='adjuntos_compra',
        verbose_name='Subido por', null=True, blank=True,
    )
    fecha_subida = models.DateTimeField('Fecha de subida', auto_now_add=True)

    class Meta:
        verbose_name = 'Adjunto de compra'
        verbose_name_plural = 'Adjuntos de compra'
        ordering = ['-fecha_subida']

    def __str__(self):
        return f'Adjunto {self.get_tipo_display()} - {self.compra.numero}'


class AbonoCuentaPorPagar(models.Model):
    cuenta = models.ForeignKey(CuentaPorPagar, on_delete=models.PROTECT, related_name='abonos')
    metodo = models.ForeignKey('company.PaymentMethod', on_delete=models.PROTECT)
    valor = models.DecimalField(max_digits=14, decimal_places=2)
    fecha = models.DateTimeField(auto_now_add=True)
    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    nota = models.CharField(max_length=200, blank=True)
    referencia = models.UUIDField()
    movimiento_caja = models.OneToOneField('cashregister.CashMovement', on_delete=models.PROTECT, null=True, blank=True)
    movimiento_tesoreria = models.OneToOneField('company.MovimientoMetodoPago', on_delete=models.PROTECT, null=True, blank=True)
    reversa_de = models.OneToOneField('self', on_delete=models.PROTECT, null=True, blank=True, related_name='reversa')

    class Meta:
        ordering = ['-fecha', '-pk']
        constraints = [
            models.UniqueConstraint(fields=['cuenta', 'referencia'], name='compras_abono_referencia_unica'),
            models.CheckConstraint(condition=models.Q(valor__gt=0), name='compras_abono_valor_positivo'),
        ]


class CompraReparto(models.Model):
    """Reparto planeado de una compra hacia una sucursal (Fase 3 de
    sucursales): "de lo que compré de este producto, X unidades son para
    esta sucursal".

    Se guarda por PRODUCTO (no por ítem) a propósito: al editar un
    borrador los ítems se reemplazan por completo, y así el reparto no
    se pierde ni queda apuntando a un ítem borrado. Al confirmar la
    compra, cada reparto se convierte en un `TransferenciaInventario`
    PENDIENTE (ver `purchases.services.confirmar_compra`): la sucursal
    debe confirmar la recepción antes de que el stock entre a su
    inventario.
    """

    compra = models.ForeignKey(
        Compra, on_delete=models.CASCADE, related_name='repartos', verbose_name='Compra',
    )
    producto = models.ForeignKey(
        Product, on_delete=models.PROTECT, related_name='repartos_compra', verbose_name='Producto',
    )
    empresa_destino = models.ForeignKey(
        'tenants.Empresa', on_delete=models.PROTECT, related_name='repartos_compra_recibidos',
        verbose_name='Sucursal destino',
    )
    cantidad = models.DecimalField('Cantidad', max_digits=12, decimal_places=3, validators=[MinValueValidator(0)])

    class Meta:
        verbose_name = 'Reparto de compra'
        verbose_name_plural = 'Repartos de compra'
        unique_together = [('compra', 'producto', 'empresa_destino')]
        ordering = ['id']

    def __str__(self):
        return f'{self.cantidad} x {self.producto} → {self.empresa_destino}'


# ===========================================================================
# Órdenes de compra y Recepción de mercancía
#
# Flujo: OrdenCompra (borrador → pendiente → aprobada) → RecepcionMercancia
# (total o parcial; SOLO al confirmarla entra el stock y el Kardex) →
# Compra (factura de compra, contado o crédito, generada desde la recepción;
# no vuelve a mover inventario) → Caja / Tesorería / Cuenta por pagar.
# Crear, editar o aprobar una orden NUNCA toca inventario.
# ===========================================================================

def calcular_totales(subtotal, descuento_porcentaje, iva_porcentaje):
    """Misma fórmula que `Compra.recalcular()` (descuento % sobre el
    subtotal, IVA sobre la base gravable). Devuelve
    `(subtotal, descuento_valor, iva_valor, total)` redondeados a 2
    decimales."""
    cent = Decimal('0.01')
    subtotal = Decimal(subtotal or 0)
    pct = Decimal(descuento_porcentaje or 0)
    descuento = (subtotal * pct / Decimal('100')).quantize(cent) if pct > 0 else Decimal('0.00')
    if descuento > subtotal:
        descuento = subtotal
    base = subtotal - descuento
    iva = (base * Decimal(iva_porcentaje or 0) / Decimal('100')).quantize(cent)
    return subtotal.quantize(cent), descuento, iva, (base + iva).quantize(cent)


class ConsecutivoCompras(models.Model):
    """Contador por empresa y tipo de documento (OC, RM). Se incrementa con
    un UPDATE atómico, nunca con MAX()+1."""

    class Tipo(models.TextChoices):
        ORDEN = 'OC', 'Orden de compra'
        RECEPCION = 'RM', 'Recepción de mercancía'

    empresa = models.ForeignKey('tenants.Empresa', on_delete=models.CASCADE, related_name='+')
    tipo = models.CharField(max_length=2, choices=Tipo.choices)
    ultimo = models.PositiveIntegerField(default=0)

    class Meta:
        verbose_name = 'Consecutivo de compras'
        verbose_name_plural = 'Consecutivos de compras'
        constraints = [
            models.UniqueConstraint(fields=['empresa', 'tipo'], name='unico_consecutivo_compras_por_tipo'),
        ]

    @classmethod
    def siguiente(cls, empresa, tipo):
        """Devuelve el próximo número formateado (ej. `OC-000001`). Debe
        llamarse dentro de la misma transacción que crea el documento: si
        esta se revierte, el número no se consume."""
        from django.db import transaction
        from django.db.models import F
        with transaction.atomic():
            cls.objects.get_or_create(empresa=empresa, tipo=tipo)
            cls.objects.filter(empresa=empresa, tipo=tipo).update(ultimo=F('ultimo') + 1)
            n = cls.objects.get(empresa=empresa, tipo=tipo).ultimo
        return f'{tipo}-{n:06d}'


class OrdenCompra(models.Model):
    """Orden de compra a un proveedor. No mueve inventario."""

    class Estado(models.TextChoices):
        BORRADOR = 'borrador', 'Borrador'
        PENDIENTE = 'pendiente', 'Pendiente de aprobación'
        APROBADA = 'aprobada', 'Aprobada'
        PARCIAL = 'parcial', 'Parcialmente recibida'
        RECIBIDA = 'recibida', 'Recibida'
        CANCELADA = 'cancelada', 'Cancelada'

    empresa = models.ForeignKey(
        'tenants.Empresa', on_delete=models.CASCADE, related_name='ordenes_compra', verbose_name='Empresa',
    )
    numero = models.CharField('Número', max_length=20, editable=False)
    proveedor = models.ForeignKey(
        Proveedor, on_delete=models.PROTECT, related_name='ordenes_compra', verbose_name='Proveedor',
    )
    estado = models.CharField('Estado', max_length=12, choices=Estado.choices, default=Estado.BORRADOR, db_index=True)
    bodega = models.ForeignKey(
        'inventory.Bodega', on_delete=models.PROTECT, null=True, blank=True, related_name='ordenes_compra',
        verbose_name='Bodega de destino', help_text='Vacío = bodega principal de la empresa.',
    )
    forma_pago = models.CharField(
        'Forma de pago prevista', max_length=10, choices=Compra.FormaPago.choices, default=Compra.FormaPago.CONTADO,
    )
    fecha = models.DateTimeField('Fecha de emisión', auto_now_add=True)
    fecha_esperada = models.DateField('Entrega esperada', null=True, blank=True)

    subtotal = models.DecimalField('Subtotal', max_digits=14, decimal_places=2, default=0)
    descuento_porcentaje = models.DecimalField('Descuento (%)', max_digits=5, decimal_places=2, default=0)
    descuento_valor = models.DecimalField('Descuento ($)', max_digits=14, decimal_places=2, default=0)
    iva_porcentaje = models.DecimalField('IVA (%)', max_digits=5, decimal_places=2, default=IVA_POR_DEFECTO)
    iva_valor = models.DecimalField('IVA ($)', max_digits=14, decimal_places=2, default=0)
    total = models.DecimalField('Total', max_digits=14, decimal_places=2, default=0)
    observaciones = models.TextField('Observaciones', blank=True)

    creado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True,
        related_name='ordenes_compra_creadas', verbose_name='Creado por',
    )
    aprobado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True,
        related_name='ordenes_compra_aprobadas', verbose_name='Aprobado por',
    )
    fecha_aprobacion = models.DateTimeField('Fecha de aprobación', null=True, blank=True)
    cancelado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True,
        related_name='ordenes_compra_canceladas', verbose_name='Cancelado por',
    )
    fecha_cancelacion = models.DateTimeField('Fecha de cancelación', null=True, blank=True)
    motivo_cancelacion = models.CharField('Motivo de cancelación', max_length=255, blank=True)

    class Meta:
        verbose_name = 'Orden de compra'
        verbose_name_plural = 'Órdenes de compra'
        ordering = ['-fecha', '-id']
        constraints = [
            models.UniqueConstraint(fields=['empresa', 'numero'], name='unica_orden_compra_numero_por_empresa'),
        ]

    def __str__(self):
        return f'{self.numero} - {self.proveedor}'

    @property
    def es_editable(self):
        return self.estado in (self.Estado.BORRADOR, self.Estado.PENDIENTE)

    @property
    def puede_recibir(self):
        return self.estado in (self.Estado.APROBADA, self.Estado.PARCIAL)

    @property
    def puede_cancelarse(self):
        return self.estado in (self.Estado.BORRADOR, self.Estado.PENDIENTE, self.Estado.APROBADA)

    @property
    def unidades_ordenadas(self):
        return sum(i.cantidad for i in self.items.all())

    @property
    def unidades_recibidas(self):
        return sum(i.cantidad_recibida for i in self.items.all())

    @property
    def porcentaje_recibido(self):
        total = self.unidades_ordenadas
        return int(round(100 * min(self.unidades_recibidas, total) / total)) if total else 0

    def recalcular(self, guardar=True):
        subtotal = sum((i.subtotal for i in self.items.all()), Decimal('0'))
        self.subtotal, self.descuento_valor, self.iva_valor, self.total = calcular_totales(
            subtotal, self.descuento_porcentaje, self.iva_porcentaje,
        )
        if guardar:
            self.save(update_fields=['subtotal', 'descuento_valor', 'iva_valor', 'total'])


class ItemOrdenCompra(models.Model):
    orden = models.ForeignKey(OrdenCompra, on_delete=models.CASCADE, related_name='items', verbose_name='Orden')
    producto = models.ForeignKey(
        Product, on_delete=models.PROTECT, related_name='ordenes_compra_items', verbose_name='Producto',
    )
    cantidad = models.DecimalField('Cantidad ordenada', default=1, max_digits=12, decimal_places=3, validators=[MinValueValidator(0)])
    cantidad_recibida = models.DecimalField(
        'Cantidad recibida', default=0,
        help_text='Unidades aceptadas en recepciones confirmadas (las dañadas o devueltas no cuentan).',
        max_digits=12, decimal_places=3, validators=[MinValueValidator(0)],
    )
    costo_unitario = models.DecimalField('Costo unitario', max_digits=12, decimal_places=2, default=0)
    descuento = models.DecimalField('Descuento ($)', max_digits=12, decimal_places=2, default=0)
    subtotal = models.DecimalField('Subtotal', max_digits=14, decimal_places=2, default=0)

    class Meta:
        verbose_name = 'Ítem de orden de compra'
        verbose_name_plural = 'Ítems de orden de compra'
        ordering = ['id']

    def __str__(self):
        return f'{self.cantidad} x {self.producto.nombre}'

    @property
    def pendiente(self):
        return max(0, self.cantidad - self.cantidad_recibida)

    def calcular_subtotal(self):
        bruto = self.costo_unitario * self.cantidad
        self.subtotal = (bruto - (self.descuento or Decimal('0'))).quantize(Decimal('0.01'))
        return self.subtotal

    def save(self, *args, **kwargs):
        self.calcular_subtotal()
        super().save(*args, **kwargs)


class RecepcionMercancia(models.Model):
    """Ingreso físico (total o parcial) de la mercancía de una orden. Solo al
    CONFIRMARLA entra el stock (`purchases.services.confirmar_recepcion`)."""

    class Estado(models.TextChoices):
        BORRADOR = 'borrador', 'Borrador'
        CONFIRMADA = 'confirmada', 'Confirmada'
        ANULADA = 'anulada', 'Anulada'

    empresa = models.ForeignKey(
        'tenants.Empresa', on_delete=models.CASCADE, related_name='recepciones_mercancia', verbose_name='Empresa',
    )
    numero = models.CharField('Número', max_length=20, editable=False)
    orden = models.ForeignKey(
        OrdenCompra, on_delete=models.PROTECT, related_name='recepciones', verbose_name='Orden de compra',
    )
    proveedor = models.ForeignKey(
        Proveedor, on_delete=models.PROTECT, related_name='recepciones', verbose_name='Proveedor',
    )
    estado = models.CharField('Estado', max_length=12, choices=Estado.choices, default=Estado.BORRADOR, db_index=True)
    fecha_recepcion = models.DateField('Fecha de recepción')
    numero_factura_proveedor = models.CharField(
        'N.º de factura / remisión del proveedor', max_length=50, blank=True,
    )
    bodega = models.ForeignKey(
        'inventory.Bodega', on_delete=models.PROTECT, null=True, blank=True, related_name='recepciones',
        verbose_name='Bodega de destino', help_text='Vacío = bodega de la orden o la principal.',
    )
    observaciones = models.TextField('Observaciones', blank=True)
    fecha_creacion = models.DateTimeField('Fecha de registro', auto_now_add=True)
    creado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True,
        related_name='recepciones_creadas', verbose_name='Registrada por',
    )
    confirmado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True,
        related_name='recepciones_confirmadas', verbose_name='Confirmada por',
    )
    fecha_confirmacion = models.DateTimeField('Fecha de confirmación', null=True, blank=True)
    compra = models.OneToOneField(
        Compra, on_delete=models.PROTECT, null=True, blank=True, related_name='recepcion_origen',
        verbose_name='Factura de compra generada',
    )

    class Meta:
        verbose_name = 'Recepción de mercancía'
        verbose_name_plural = 'Recepciones de mercancía'
        ordering = ['-fecha_recepcion', '-id']
        constraints = [
            models.UniqueConstraint(fields=['empresa', 'numero'], name='unica_recepcion_numero_por_empresa'),
        ]

    def __str__(self):
        return f'{self.numero} - {self.proveedor}'

    @property
    def total_recibido(self):
        return sum(i.cantidad_recibida for i in self.items.all())

    @property
    def total_aceptado(self):
        return sum(i.cantidad_aceptada for i in self.items.all())

    @property
    def total_danado(self):
        return sum(i.cantidad_danada for i in self.items.all())

    @property
    def total_devuelto(self):
        return sum(i.cantidad_devuelta for i in self.items.all())

    @property
    def total_faltante(self):
        return sum(i.cantidad_faltante for i in self.items.all())

    @property
    def valor_aceptado(self):
        return sum((i.valor_aceptado for i in self.items.all()), Decimal('0')).quantize(Decimal('0.01'))

    @property
    def puede_facturarse(self):
        return (
            self.estado == self.Estado.CONFIRMADA and self.compra_id is None and self.total_aceptado > 0
        )


class ItemRecepcion(models.Model):
    recepcion = models.ForeignKey(
        RecepcionMercancia, on_delete=models.CASCADE, related_name='items', verbose_name='Recepción',
    )
    item_orden = models.ForeignKey(
        ItemOrdenCompra, on_delete=models.PROTECT, related_name='recepciones_items', verbose_name='Ítem de la orden',
    )
    producto = models.ForeignKey(
        Product, on_delete=models.PROTECT, related_name='recepciones_items', verbose_name='Producto',
    )
    cantidad_recibida = models.DecimalField('Cantidad recibida (física)', default=0, max_digits=12, decimal_places=3, validators=[MinValueValidator(0)])
    cantidad_danada = models.DecimalField('Dañada', default=0, max_digits=12, decimal_places=3, validators=[MinValueValidator(0)])
    cantidad_devuelta = models.DecimalField('Devuelta al proveedor', default=0, max_digits=12, decimal_places=3, validators=[MinValueValidator(0)])
    cantidad_faltante = models.DecimalField('Faltante', default=0, max_digits=12, decimal_places=3, validators=[MinValueValidator(0)])
    costo_unitario = models.DecimalField('Costo unitario', max_digits=12, decimal_places=2, default=0)
    precio_venta = models.DecimalField(
        'Precio de venta', max_digits=12, decimal_places=2, null=True, blank=True,
        help_text='Opcional: si se indica, actualiza el precio de venta del producto en esta empresa al confirmar.',
    )
    observacion = models.CharField('Observación', max_length=200, blank=True)

    class Meta:
        verbose_name = 'Ítem de recepción'
        verbose_name_plural = 'Ítems de recepción'
        ordering = ['id']

    def __str__(self):
        return f'{self.cantidad_aceptada} x {self.producto.nombre}'

    @property
    def cantidad_aceptada(self):
        """Lo que entra al inventario: recibido menos dañado y devuelto."""
        return max(0, self.cantidad_recibida - self.cantidad_danada - self.cantidad_devuelta)

    @property
    def valor_aceptado(self):
        return (self.costo_unitario * self.cantidad_aceptada).quantize(Decimal('0.01'))


class EventoCompra(models.Model):
    """Historial (bitácora) de una orden de compra y de sus recepciones."""

    orden = models.ForeignKey(OrdenCompra, on_delete=models.CASCADE, related_name='eventos')
    recepcion = models.ForeignKey(
        RecepcionMercancia, on_delete=models.SET_NULL, null=True, blank=True, related_name='eventos',
    )
    usuario = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='+',
    )
    accion = models.CharField('Acción', max_length=40)
    detalle = models.CharField('Detalle', max_length=255, blank=True)
    fecha = models.DateTimeField('Fecha', auto_now_add=True)

    class Meta:
        verbose_name = 'Evento de compra'
        verbose_name_plural = 'Historial de compras'
        ordering = ['-fecha', '-id']

    def __str__(self):
        return f'{self.orden.numero}: {self.accion}'


class EscaneoFactura(models.Model):
    """Extracción original y revisiones realizadas desde el formulario de compra."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    empresa = models.ForeignKey('tenants.Empresa', on_delete=models.CASCADE)
    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
    compra = models.OneToOneField(Compra, null=True, blank=True, on_delete=models.SET_NULL,
                                  related_name='escaneo_factura')
    referencia = models.UUIDField(null=True, db_index=True)
    creado = models.DateTimeField(auto_now_add=True)
    nombre_archivo = models.CharField(max_length=255)
    archivo = models.FileField(upload_to='compras/escaneos/%Y/%m/')
    estado = models.CharField(max_length=20, default='pendiente')
    contenido_archivo = models.BinaryField(null=True, editable=False)
    extraccion = models.JSONField(default=dict)
    revisiones = models.JSONField(default=list)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=['usuario'], condition=models.Q(estado__in=('cargando', 'procesando')),
                name='un_escaneo_ocr_procesando_por_usuario',
            ),
        ]

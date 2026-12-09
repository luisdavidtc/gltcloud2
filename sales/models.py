"""
Modelos de la app sales (Ventas).

Define la venta (Sale) y sus líneas de detalle (SaleItem).
Maneja cálculos de subtotal, descuentos, IVA (19% por defecto),
total y ganancia.

Auditoría de arquitectura multiempresa: `Sale.empresa` se agregó con el
mismo patrón seguro de 3 pasos que `inventory`/`clients`/`providers`
(nullable -> backfill -> NOT NULL); ver sales/migrations/0004, 0005, 0006.
`SaleItem` NO tiene su propio campo `empresa`: siempre se accede a
través de `venta` (`SaleItem.venta.empresa`), así que hereda el
aislamiento de su padre sin duplicar el campo — mismo criterio ya usado
en `RepairPart`/`RepairEvidence` respecto de `RepairOrder`.
"""

from decimal import Decimal

from django.conf import settings
from django.core.serializers.json import DjangoJSONEncoder
from django.core.validators import MinValueValidator
from django.db import models, transaction
from django.db.models.functions import Lower

from clients.models import Client
from inventory.models import Product

# IVA por defecto en Colombia
IVA_POR_DEFECTO = Decimal('19.00')


class ResponsablePOS(models.Model):
    empresa = models.ForeignKey('tenants.Empresa', on_delete=models.PROTECT)
    nombre = models.CharField(max_length=120)
    activo = models.BooleanField(default=True)

    class Meta:
        verbose_name = 'Responsable POS'
        verbose_name_plural = 'Responsables POS'
        ordering = ['nombre', 'pk']
        constraints = [
            models.UniqueConstraint(Lower('nombre'), 'empresa', name='sales_responsable_nombre_empresa'),
        ]

    def __str__(self):
        return self.nombre

    def save(self, *args, **kwargs):
        campos = kwargs.get('update_fields')
        if campos is None or 'nombre' in campos:
            self.nombre = self.nombre.upper()
        super().save(*args, **kwargs)


class Sale(models.Model):
    """Venta realizada a un cliente."""

    class Estado(models.TextChoices):
        PENDIENTE = 'pendiente', 'Pendiente'
        APERTURA = 'apertura', 'Saldo inicial'
        COMPLETADA = 'completada', 'Completada'
        ANULADA = 'anulada', 'Anulada'

    class MetodoPago(models.TextChoices):
        """Métodos de pago admitidos al facturar una venta.

        Se define como TextChoices (igual que Estado) para quedar
        preparado para futuros reportes/estadísticas por método de pago
        mediante `Sale.objects.values('metodo_pago').annotate(...)`.

        Solo EFECTIVO suma al saldo de caja (ver
        cashregister.services.registrar_venta_en_caja); el resto de
        métodos no mueven efectivo pero sí se listan en el cierre de
        caja agrupados por método (ver CashSession.ventas_del_periodo).

        MIXTO se agregó junto con `SalePayment` (pagos divididos): una
        venta con 2 o más líneas de pago queda marcada como MIXTO acá
        (resumen rápido para listados/filtros/PDF que ya leían este
        campo), y el detalle real de cuánto se pagó con cada método
        vive en `Sale.pagos`. Nunca se asigna a una línea individual de
        `SalePayment.metodo_pago` (ver ese modelo).
        """
        EFECTIVO = 'efectivo', 'Efectivo'
        TARJETA_DEBITO = 'tarjeta_debito', 'Tarjeta Débito'
        TARJETA_CREDITO = 'tarjeta_credito', 'Tarjeta Crédito'
        TRANSFERENCIA = 'transferencia', 'Transferencia Bancaria'
        NEQUI = 'nequi', 'Nequi'
        DAVIPLATA = 'daviplata', 'Daviplata'
        CREDITO = 'credito', 'Crédito'
        MIXTO = 'mixto', 'Pago mixto'

    empresa = models.ForeignKey(
        'tenants.Empresa',
        on_delete=models.CASCADE,
        related_name='ventas',
        verbose_name='Empresa',
    )
    cliente = models.ForeignKey(
        Client,
        on_delete=models.PROTECT,
        related_name='ventas',
        verbose_name='Cliente',
    )
    vendedor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name='ventas',
        verbose_name='Vendedor',
        null=True,
        blank=True,
    )
    responsable = models.ForeignKey(
        ResponsablePOS, on_delete=models.PROTECT, null=True, blank=True,
        related_name='ventas', verbose_name='Responsable comercial',
    )
    sesion_caja = models.ForeignKey(
        'cashregister.CashSession',
        on_delete=models.PROTECT,
        related_name='ventas_registradas',
        verbose_name='Sesión de caja',
        null=True,
        blank=True,
        help_text=(
            'Sesión de caja abierta a la que quedó asociada esta venta al '
            'crearse (ver sales.views.sale_create y '
            'repairs.models.RepairOrder.facturar, que la exigen siempre). '
            'Nula únicamente en ventas creadas antes de esta regla.'
        ),
    )
    fecha = models.DateTimeField('Fecha', auto_now_add=True)

    invoice_number = models.PositiveIntegerField(
        'Número de factura',
        null=True,
        blank=True,
        help_text=(
            'Consecutivo de facturación asignado de forma atómica al confirmar '
            'la venta (ver Sale.asignar_numero_factura). Nulo en ventas antiguas '
            'creadas antes de activar la numeración; nunca se reutiliza ni se '
            'genera retroactivamente.'
        ),
    )

    subtotal = models.DecimalField('Subtotal', max_digits=14, decimal_places=2, default=0)
    cupon_codigo = models.CharField('Cupón aplicado', max_length=40, blank=True)
    cupon_documento = models.CharField(max_length=30, blank=True, editable=False)
    cupon_productos = models.JSONField(default=list, blank=True, editable=False)
    descuento_porcentaje = models.DecimalField('Descuento (%)', max_digits=5, decimal_places=2, default=0)
    descuento_valor = models.DecimalField('Descuento ($)', max_digits=14, decimal_places=2, default=0)
    iva_porcentaje = models.DecimalField('IVA (%)', max_digits=5, decimal_places=2, default=IVA_POR_DEFECTO)
    iva_valor = models.DecimalField('IVA ($)', max_digits=14, decimal_places=2, default=0)
    total = models.DecimalField('Total', max_digits=14, decimal_places=2, default=0)
    ganancia = models.DecimalField('Ganancia', max_digits=14, decimal_places=2, default=0)

    observaciones = models.TextField('Observaciones', blank=True)
    documento_apertura = models.CharField('Documento de apertura', max_length=50, blank=True)
    estado = models.CharField(
        'Estado',
        max_length=20,
        choices=Estado.choices,
        default=Estado.COMPLETADA,
    )
    motivo_anulacion = models.TextField('Motivo de anulación', blank=True)
    anulada_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='ventas_anuladas', verbose_name='Anulada por',
    )
    fecha_anulacion = models.DateTimeField('Fecha de anulación', null=True, blank=True)
    metodo_pago = models.CharField(
        'Método de pago',
        max_length=20,
        choices=MetodoPago.choices,
        default=MetodoPago.EFECTIVO,
        db_index=True,
        help_text='Forma en la que el cliente pagó la factura.',
    )

    class Meta:
        verbose_name = 'Venta'
        verbose_name_plural = 'Ventas'
        ordering = ['-fecha']
        constraints = [
            # El consecutivo de factura es POR EMPRESA (InvoiceSettings por
            # Company): la unicidad también. Antes era global y la primera
            # venta de una segunda empresa chocaba con el nº 1 de la primera
            # (IntegrityError -> error 500 y la venta no se registraba).
            models.UniqueConstraint(
                fields=['empresa', 'invoice_number'], name='unico_invoice_number_por_empresa',
            ),
        ]

    def save(self, *args, **kwargs):
        # Solo la creación/finalización exige caja: no bloquea consulta,
        # anulación o mantenimiento de ventas históricas ya completadas.
        finalizar = self.estado == self.Estado.COMPLETADA and (
            self._state.adding or type(self).objects.filter(pk=self.pk, estado=self.Estado.PENDIENTE).exists()
        )
        if finalizar:
            from cashregister.daily import validar_sesion_actual
            with transaction.atomic():
                validar_sesion_actual(self.sesion_caja, self.vendedor, self.empresa, roles=('admin', 'vendedor', 'cajero', 'tecnico'))
                return super().save(*args, **kwargs)
        return super().save(*args, **kwargs)

    def __str__(self):
        return f'Venta #{self.pk} - {self.cliente.nombre_completo}' 

    @property
    def responsable_display(self):
        if self.responsable_id:
            return self.responsable.nombre
        if self.vendedor_id:
            return self.vendedor.get_full_name() or self.vendedor.username
        return '—'

    @property
    def numero(self):
        """Número de venta formateado (identificador interno, para uso en el ERP)."""
        return f'V-{self.pk:05d}'

    @property
    def numero_factura(self):
        """Número de factura formateado con ceros (6 dígitos), sin prefijo.

        Devuelve None si la venta todavía no tiene consecutivo asignado
        (ventas antiguas anteriores a este módulo). No se genera
        retroactivamente: el template debe mostrar "Sin asignar" en ese caso.
        El prefijo (ej. "FE") se combina en el template a partir de
        InvoiceSettings.prefijo_facturacion, ya que este modelo no conoce
        la configuración de empresa.
        """
        if self.invoice_number is None:
            return None
        return f'{self.invoice_number:06d}'

    def asignar_numero_factura(self):
        """Asigna el siguiente consecutivo de facturación de forma atómica.

        Debe invocarse dentro de una transacción atómica ya abierta por
        quien llama (ej. sale_create), para que el bloqueo de fila
        (select_for_update) y el guardado del consecutivo incrementado
        formen una sola unidad con el resto de la creación de la venta.

        No hace nada si la venta ya tiene un invoice_number (evita
        reasignar o duplicar en llamadas repetidas).
        """
        if self.invoice_number is not None:
            return

        from company.models import Company, InvoiceSettings
        from cashregister.daily import validar_sesion_actual
        validar_sesion_actual(self.sesion_caja, self.vendedor, self.empresa, roles=('admin', 'vendedor', 'cajero', 'tecnico'))

        empresa = Company.para_empresa(self.empresa)
        # Garantiza que exista la fila antes de bloquearla; select_for_update
        # no puede bloquear un registro que aún no existe.
        InvoiceSettings.objects.get_or_create(company=empresa)
        facturacion = InvoiceSettings.objects.select_for_update().get(company=empresa)

        numero_asignado = facturacion.consecutivo_actual
        facturacion.consecutivo_actual = numero_asignado + 1
        facturacion.save(update_fields=['consecutivo_actual'])

        self.invoice_number = numero_asignado
        self.save(update_fields=['invoice_number'])

    def recalcular(self, guardar=True):
        """
        Recalcula los totales de la venta a partir de sus ítems.

        IMPORTANTE — IVA incluido en el precio (Colombia): a diferencia de
        `purchases.Purchase` y `repairs.RepairOrder` (donde el IVA se suma
        aparte sobre una base), en `sales.Sale` el precio de venta que se
        carga en cada `SaleItem` YA es el precio final que paga el cliente.
        El IVA nunca se suma de nuevo: solo se desglosa hacia adentro del
        precio para efectos tributarios (ver `SaleItem.base_gravable` e
        `iva_valor`, que usan `SaleItem.iva_porcentaje` — una copia
        histórica de `Product.impuesto_venta_porcentaje` tomada al
        agregar el ítem, según `Product.tipo_iva_venta` sea Gravado o no).

        subtotal = suma de subtotales de ítems (ya con IVA incluido)
        descuento_valor = descuento_porcentaje aplicado al subtotal
                          (se respeta descuento_valor si ya viene cargado y
                           el porcentaje es 0)
        total = subtotal - descuento_valor  (NUNCA se le suma el IVA:
                el total de la factura siempre es el valor vendido)
        iva_valor = desglose informativo/tributario del IVA ya contenido
                    en el total (prorrateado si hay descuento global)
        ganancia = (precio_unitario - precio_compra) * cantidad por ítem,
                   menos el descuento aplicado. Dato administrativo: no se
                   muestra en el POS (ver sale_form.html).
        """
        items = list(self.items.all())
        subtotal = sum((it.subtotal for it in items), Decimal('0'))

        # Descuento: prioriza el porcentaje si es > 0, si no usa el valor fijo
        if self.descuento_porcentaje and self.descuento_porcentaje > 0:
            descuento_valor = (subtotal * self.descuento_porcentaje / Decimal('100'))
        else:
            descuento_valor = self.descuento_valor or Decimal('0')

        descuento_valor = descuento_valor.quantize(Decimal('0.01'))
        if descuento_valor > subtotal:
            descuento_valor = subtotal

        # El total SIEMPRE es lo que se vendió: subtotal menos descuento.
        # El IVA no se suma; ya viene incluido en el precio de cada ítem.
        total = (subtotal - descuento_valor).quantize(Decimal('0.01'))

        # IVA contenido en el total, solo para efectos tributarios.
        # Se calcula primero "en bruto" (antes del descuento global) sumando
        # el desglose de cada línea, y luego se prorratea proporcionalmente
        # al descuento aplicado, de forma que base + IVA siempre cuadre
        # exactamente con `total`.
        iva_bruto = sum((it.iva_valor for it in items), Decimal('0'))
        if subtotal > 0:
            factor_descuento = (subtotal - descuento_valor) / subtotal
        else:
            factor_descuento = Decimal('1')
        if self.cupon_productos:
            elegibles = [it for it in items if it.producto_id in self.cupon_productos]
            subtotal_elegible = sum((it.subtotal for it in elegibles), Decimal('0'))
            iva_elegible = sum((it.iva_valor for it in elegibles), Decimal('0'))
            rebaja_iva = iva_elegible * descuento_valor / subtotal_elegible if subtotal_elegible else 0
            iva_valor = (iva_bruto - rebaja_iva).quantize(Decimal('0.01'))
        else:
            iva_valor = (iva_bruto * factor_descuento).quantize(Decimal('0.01'))

        # % de IVA efectivo (promedio ponderado, solo informativo para
        # mostrar en el detalle/impresión; no se usa en ningún cálculo).
        base_gravable = (total - iva_valor).quantize(Decimal('0.01'))
        if base_gravable > 0:
            self.iva_porcentaje = (iva_valor / base_gravable * Decimal('100')).quantize(Decimal('0.01'))
        else:
            self.iva_porcentaje = Decimal('0.00')

        # Ganancia bruta de los ítems
        ganancia_items = sum(
            ((it.precio_unitario - it.precio_compra) * it.cantidad - it.descuento for it in items),
            Decimal('0'),
        )
        # Se descuenta el descuento global de la ganancia
        ganancia = (ganancia_items - descuento_valor).quantize(Decimal('0.01'))

        self.subtotal = subtotal.quantize(Decimal('0.01'))
        self.descuento_valor = descuento_valor
        self.iva_valor = iva_valor
        self.total = total
        self.ganancia = ganancia
        if guardar:
            self.save(update_fields=[
                'subtotal', 'descuento_valor', 'iva_valor', 'total', 'ganancia',
                'iva_porcentaje',
            ])

    def monto_pagado_con(self, codigo_metodo_pago):
        """Suma de `SalePayment.valor` de esta venta para un método de
        pago dado, identificado por su `codigo` (ej. 'efectivo',
        'credito'; ver `company.models.PaymentMethod`), no por su
        nombre editable ni por su pk.

        Fuente de verdad para todo lo que necesite saber "cuánto de esta
        venta se pagó en efectivo/tarjeta/crédito/etc.", ya sea que la
        venta tenga una sola línea de pago o varias (pago mixto). Usada
        por `cashregister.services.registrar_venta_en_caja` (solo la
        porción en efectivo) y por la validación/reverso de cupo de
        crédito (solo la porción a crédito) en `sales.views`.
        """
        return sum(
            (p.valor for p in self.pagos.all() if p.metodo_pago.codigo == codigo_metodo_pago),
            Decimal('0'),
        )

    @property
    def forma_pago_display(self):
        """Texto de la forma de pago para mostrar en listados, tickets,
        impresión y reportes. Usa el nombre real y editable del/los
        `PaymentMethod` de sus `SalePayment` -no el `Sale.metodo_pago`
        heredado, que solo guarda un código o 'mixto' como resumen-, así
        que refleja los métodos tal como los llamó el administrador
        (ej. "Addi" en vez de un código genérico)."""
        pagos = list(self.pagos.all())
        if not pagos:
            return self.get_metodo_pago_display()
        if len(pagos) == 1:
            return pagos[0].metodo_pago.nombre
        return ' + '.join(p.metodo_pago.nombre for p in pagos)

    @property
    def es_pago_mixto(self):
        """True si la venta se pagó con 2 o más métodos distintos."""
        return self.pagos.count() > 1


class SaleItem(models.Model):
    """Línea de detalle de una venta."""

    venta = models.ForeignKey(
        Sale,
        on_delete=models.CASCADE,
        related_name='items',
        verbose_name='Venta',
    )
    producto = models.ForeignKey(
        Product,
        on_delete=models.PROTECT,
        related_name='ventas_items',
        verbose_name='Producto',
    )
    movio_inventario = models.BooleanField(default=True, editable=False)
    cantidad = models.DecimalField('Cantidad', default=1, max_digits=12, decimal_places=3, validators=[MinValueValidator(0)])
    precio_unitario = models.DecimalField('Precio unitario', max_digits=12, decimal_places=2, default=0)
    precio_compra = models.DecimalField('Precio de compra', max_digits=12, decimal_places=2, default=0)
    descuento = models.DecimalField('Descuento ($)', max_digits=12, decimal_places=2, default=0)
    subtotal = models.DecimalField('Subtotal', max_digits=14, decimal_places=2, default=0)
    iva_porcentaje = models.DecimalField(
        'IVA (%) del producto', max_digits=5, decimal_places=2, default=0,
        help_text=(
            'Copia histórica de Product.impuesto_venta_porcentaje tomada al '
            'agregar el ítem a la venta (0 si el producto era Excluido o '
            'Exento). `precio_unitario` YA incluye este IVA: nunca se suma '
            'aparte, solo se usa para desglosar la base gravable hacia '
            'adentro del precio (ver `base_gravable` e `iva_valor`).'
        ),
    )

    class Meta:
        verbose_name = 'Ítem de venta'
        verbose_name_plural = 'Ítems de venta'

    def __str__(self):
        return f'{self.cantidad} x {self.producto.nombre}'

    def calcular_subtotal(self):
        """Calcula el subtotal de la línea (cantidad * precio - descuento).

        `precio_unitario` ya incluye IVA, así que este subtotal es el valor
        final de la línea (lo que realmente paga el cliente por ella).
        """
        bruto = self.precio_unitario * self.cantidad
        self.subtotal = (bruto - (self.descuento or Decimal('0'))).quantize(Decimal('0.01'))
        return self.subtotal

    @property
    def base_gravable(self):
        """Valor de la línea sin IVA (base gravable), extraído desde adentro
        de `subtotal` usando `iva_porcentaje`. Si el producto no tiene IVA
        (Excluido/Exento, `iva_porcentaje` = 0), la base es igual al subtotal."""
        if self.iva_porcentaje and self.iva_porcentaje > 0:
            return (self.subtotal / (1 + self.iva_porcentaje / Decimal('100'))).quantize(Decimal('0.01'))
        return self.subtotal

    @property
    def iva_valor(self):
        """IVA contenido en el subtotal de esta línea (solo informativo/
        tributario: nunca se suma a `subtotal`, ya está incluido en él)."""
        return (self.subtotal - self.base_gravable).quantize(Decimal('0.01'))

    def save(self, *args, **kwargs):
        self.calcular_subtotal()
        super().save(*args, **kwargs)


class SalePayment(models.Model):
    """Línea de pago de una venta (pagos mixtos: hasta 3 métodos por venta).

    Antes `Sale.metodo_pago` era el único dato de pago: una venta = un
    método por el total completo. Ahora cada venta tiene entre 1 y 3
    filas acá (una por cada método usado en el modal "Confirmar Venta"),
    y `Sale.metodo_pago` queda como resumen rápido: el método único si
    solo hay una línea, o `Sale.MetodoPago.MIXTO` si hay 2 o más (ver
    `sales.views.sale_create`). La suma de `valor` de las líneas de una
    venta siempre es igual a `Sale.total`; se valida al crear la venta,
    no acá, para no acoplar esta validación de negocio al modelo.

    No se reemplazó `Sale.metodo_pago` por completo porque buena parte
    del proyecto (reportes, PDFs, tickets, filtros de listados) ya lee
    ese campo directamente; mantenerlo evita reescribir esas pantallas.
    Las ventas anteriores a este cambio se completaron con una migración
    de backfill que les creó una única línea aquí, igual a su
    `metodo_pago`/`total` de siempre (ver migración 0014).
    """

    venta = models.ForeignKey(
        Sale,
        on_delete=models.CASCADE,
        related_name='pagos',
        verbose_name='Venta',
    )
    metodo_pago = models.ForeignKey(
        'company.PaymentMethod',
        on_delete=models.PROTECT,
        related_name='pagos',
        verbose_name='Método de pago',
        help_text='Nunca representa "Pago mixto": ese valor es solo un resumen a nivel de Sale.',
    )
    valor = models.DecimalField('Valor', max_digits=14, decimal_places=2)
    efectivo_recibido = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True)
    tercero_convenio = models.ForeignKey(
        'clients.Client', on_delete=models.PROTECT, null=True, blank=True, related_name='+',
    )
    cuenta_convenio = models.ForeignKey(
        'accounting.CuentaContable', on_delete=models.PROTECT, null=True, blank=True, related_name='+',
    )
    autorizacion_convenio = models.CharField(max_length=80, blank=True)
    voucher_convenio = models.CharField(max_length=80, blank=True)
    beneficiario_convenio = models.CharField(max_length=30, blank=True)
    extracto_convenio = models.ForeignKey(
        'accounting.LineaExtracto', on_delete=models.PROTECT, null=True, blank=True,
        related_name='pagos_convenio',
    )

    @property
    def cambio_entregado(self):
        if self.efectivo_recibido is None:
            return None
        return self.efectivo_recibido - self.valor

    class Meta:
        verbose_name = 'Pago de venta'
        verbose_name_plural = 'Pagos de venta'
        ordering = ['id']

    def save(self, *args, **kwargs):
        from cashregister.daily import validar_sesion_actual
        with transaction.atomic():
            sesion = validar_sesion_actual(self.venta.sesion_caja, self.venta.vendedor, self.venta.empresa,
                                           roles=('admin', 'vendedor', 'cajero', 'tecnico'))
            sesion.validar_metodo(self.metodo_pago)
            if not self.pk and self.metodo_pago.es_convenio and not (
                self.cuenta_convenio_id == self.metodo_pago.cuenta_convenio_id
                and self.tercero_convenio_id == self.metodo_pago.tercero_convenio_id
                and self.cuenta_convenio_id
            ):
                raise ValueError('Registra el convenio desde el cobro del POS con sus datos de autorización.')
            return super().save(*args, **kwargs)

    def __str__(self):
        return f'{self.metodo_pago.nombre}: {self.valor}' 


class EnvioVenta(models.Model):
    """Registro de cada envío de un comprobante de venta al cliente (correo o
    WhatsApp): quién lo pidió, a dónde, con qué resultado y cuántos intentos.

    Sirve para dos cosas: dejar evidencia (trazabilidad) y poder REINTENTAR un
    envío fallido sin volver a registrar nada de la venta. Un envío nunca
    bloquea ni modifica la venta: si falla, la venta sigue intacta.
    """

    class Canal(models.TextChoices):
        CORREO = 'correo', 'Correo electrónico'
        WHATSAPP = 'whatsapp', 'WhatsApp'

    class Contenido(models.TextChoices):
        FACTURA = 'factura', 'Factura / comprobante'
        CONFIRMACION = 'confirmacion', 'Confirmación de compra'
        GARANTIA = 'garantia', 'Información de garantía'

    class Estado(models.TextChoices):
        ENVIADO = 'enviado', 'Enviado'
        COMPARTIDO = 'compartido', 'Compartido por enlace (manual)'
        FALLIDO = 'fallido', 'Fallido'

    empresa = models.ForeignKey('tenants.Empresa', on_delete=models.PROTECT, related_name='envios_venta')
    venta = models.ForeignKey(Sale, on_delete=models.CASCADE, related_name='envios')
    canal = models.CharField('Canal', max_length=10, choices=Canal.choices)
    contenido = models.CharField('Contenido', max_length=15, choices=Contenido.choices, default=Contenido.FACTURA)
    destinatario = models.CharField('Destinatario', max_length=150)
    estado = models.CharField('Estado', max_length=12, choices=Estado.choices)
    error = models.TextField('Detalle del error', blank=True)
    intentos = models.PositiveSmallIntegerField('Intentos', default=1)
    usuario = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='envios_venta')
    creado = models.DateTimeField('Creado', auto_now_add=True)
    actualizado = models.DateTimeField('Actualizado', auto_now=True)

    class Meta:
        verbose_name = 'Envío de comprobante'
        verbose_name_plural = 'Envíos de comprobantes'
        ordering = ['-creado', '-id']

    def __str__(self):
        return f'{self.get_canal_display()} → {self.destinatario} ({self.get_estado_display()})'


class RegistroVentaInmutableError(Exception):
    """Se intentó modificar o borrar un registro del historial de ventas."""


class HistorialVenta(models.Model):
    """Bitácora auditable de cada cambio sobre una venta (solo inserción).

    Guarda quién, cuándo, qué acción, el motivo y los valores anteriores y
    nuevos. Una venta nunca se "edita": cada operación sensible (anulación,
    cambio de forma de pago, nota crédito/débito, devolución…) deja aquí su rastro.
    """

    class Accion(models.TextChoices):
        ANULACION = 'anulacion', 'Anulación'
        CAMBIO_PAGO = 'cambio_pago', 'Cambio de forma de pago'
        NOTA_CREDITO = 'nota_credito', 'Nota crédito'
        NOTA_DEBITO = 'nota_debito', 'Nota débito'
        DEVOLUCION = 'devolucion', 'Devolución'
        CAMBIO_PRODUCTO = 'cambio_producto', 'Cambio de producto'
        GARANTIA = 'garantia', 'Garantía'

    empresa = models.ForeignKey('tenants.Empresa', on_delete=models.PROTECT, related_name='historial_ventas')
    venta = models.ForeignKey(Sale, on_delete=models.PROTECT, related_name='historial')
    accion = models.CharField('Acción', max_length=20, choices=Accion.choices)
    usuario = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='historial_ventas')
    fecha = models.DateTimeField('Fecha', auto_now_add=True)
    motivo = models.TextField('Motivo', blank=True)
    anterior = models.JSONField('Valores anteriores', default=dict, blank=True, encoder=DjangoJSONEncoder)
    nuevo = models.JSONField('Valores nuevos', default=dict, blank=True, encoder=DjangoJSONEncoder)
    referencia = models.CharField('Documento relacionado', max_length=40, blank=True)

    class Meta:
        verbose_name = 'Historial de venta'
        verbose_name_plural = 'Historial de ventas'
        ordering = ['-fecha', '-id']

    def save(self, *args, **kwargs):
        if self.pk is not None and not self._state.adding:
            raise RegistroVentaInmutableError('El historial de ventas no se puede modificar.')
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise RegistroVentaInmutableError('El historial de ventas no se puede eliminar.')

    def __str__(self):
        return f'{self.get_accion_display()} · {self.venta_id} · {self.fecha:%d/%m/%Y %H:%M}'


class NotaVenta(models.Model):
    """Nota crédito (devolución o rebaja) o nota débito (cargo adicional) de una
    venta. Documento de solo inserción: no se edita ni se borra; si hubo un
    error se corrige con otra nota. La factura original nunca se modifica."""

    class Tipo(models.TextChoices):
        CREDITO = 'credito', 'Nota crédito'
        DEBITO = 'debito', 'Nota débito'

    class Motivo(models.TextChoices):
        DEVOLUCION = 'devolucion', 'Devolución de producto'
        CAMBIO = 'cambio', 'Cambio de producto'
        AJUSTE_PRECIO = 'ajuste_precio', 'Ajuste de precio'
        ERROR_FACTURACION = 'error_facturacion', 'Error de facturación'
        INTERESES = 'intereses', 'Intereses / cargos adicionales'
        OTRO = 'otro', 'Otro'

    empresa = models.ForeignKey('tenants.Empresa', on_delete=models.PROTECT, related_name='notas_venta')
    venta = models.ForeignKey(Sale, on_delete=models.PROTECT, related_name='notas')
    tipo = models.CharField('Tipo', max_length=8, choices=Tipo.choices)
    consecutivo = models.PositiveIntegerField('Consecutivo')
    motivo = models.CharField('Motivo', max_length=20, choices=Motivo.choices)
    detalle = models.TextField('Detalle', blank=True)
    valor = models.DecimalField('Valor', max_digits=14, decimal_places=2)
    valor_a_cartera = models.DecimalField(
        'Valor aplicado a la cartera (crédito)', max_digits=14, decimal_places=2, default=0)
    metodo_pago = models.ForeignKey(
        'company.PaymentMethod', on_delete=models.PROTECT, null=True, blank=True, related_name='notas_venta',
        verbose_name='Método de reembolso / cobro')
    reingresa_stock = models.BooleanField('Reingresa al inventario', default=False)
    sesion_caja = models.ForeignKey(
        'cashregister.CashSession', on_delete=models.PROTECT, null=True, blank=True, related_name='notas_venta')
    usuario = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='notas_venta')
    token = models.CharField('Token anti-duplicado', max_length=40, blank=True, null=True)
    fecha = models.DateTimeField('Fecha', auto_now_add=True)

    class Meta:
        verbose_name = 'Nota de venta'
        verbose_name_plural = 'Notas de venta'
        ordering = ['-fecha', '-id']
        constraints = [
            models.UniqueConstraint(fields=['empresa', 'tipo', 'consecutivo'], name='unica_nota_por_empresa_tipo_consecutivo'),
            models.UniqueConstraint(fields=['empresa', 'token'], condition=models.Q(token__isnull=False),
                                    name='unica_nota_por_token'),
        ]

    @property
    def numero(self):
        return f"{'NC' if self.tipo == self.Tipo.CREDITO else 'ND'}-{self.consecutivo:06d}"

    def save(self, *args, **kwargs):
        if self.pk is not None and not self._state.adding:
            raise RegistroVentaInmutableError('Las notas de venta no se pueden modificar.')
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise RegistroVentaInmutableError('Las notas de venta no se pueden eliminar.')

    def __str__(self):
        return f'{self.numero} · {self.venta_id}'


class NotaVentaItem(models.Model):
    """Línea devuelta de una nota crédito (cantidad y valor reconocido)."""

    nota = models.ForeignKey(NotaVenta, on_delete=models.PROTECT, related_name='items')
    item_venta = models.ForeignKey(SaleItem, on_delete=models.PROTECT, related_name='devoluciones')
    producto = models.ForeignKey(Product, on_delete=models.PROTECT, related_name='+')
    cantidad = models.DecimalField('Cantidad', max_digits=12, decimal_places=3, validators=[MinValueValidator(0)])
    valor_unitario = models.DecimalField('Valor unitario', max_digits=14, decimal_places=2)
    subtotal = models.DecimalField('Subtotal', max_digits=14, decimal_places=2)

    def save(self, *args, **kwargs):
        if self.pk is not None and not self._state.adding:
            raise RegistroVentaInmutableError('Las notas de venta no se pueden modificar.')
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise RegistroVentaInmutableError('Las notas de venta no se pueden eliminar.')


class GarantiaVenta(models.Model):
    """Garantía de un producto vendido: desde cuándo, hasta cuándo y bajo qué
    condiciones. Una por ítem de venta. Se anula sola si el ítem se devuelve
    por completo (nota crédito) o la venta se anula."""

    class Estado(models.TextChoices):
        ACTIVA = 'activa', 'Activa'
        RECLAMADA = 'reclamada', 'Reclamada'
        ANULADA = 'anulada', 'Anulada'

    empresa = models.ForeignKey('tenants.Empresa', on_delete=models.PROTECT, related_name='garantias_venta')
    venta = models.ForeignKey(Sale, on_delete=models.PROTECT, related_name='garantias')
    item_venta = models.OneToOneField(SaleItem, on_delete=models.PROTECT, related_name='garantia')
    producto = models.ForeignKey(Product, on_delete=models.PROTECT, related_name='+')
    cliente = models.ForeignKey(Client, on_delete=models.PROTECT, related_name='garantias_venta')
    fecha_inicio = models.DateField('Inicio')
    fecha_vencimiento = models.DateField('Vencimiento')
    condiciones = models.TextField('Condiciones', blank=True)
    observaciones = models.TextField('Observaciones', blank=True)
    estado = models.CharField('Estado', max_length=10, choices=Estado.choices, default=Estado.ACTIVA, db_index=True)
    creada_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='garantias_creadas')
    creada = models.DateTimeField('Creada', auto_now_add=True)

    class Meta:
        verbose_name = 'Garantía de venta'
        verbose_name_plural = 'Garantías de venta'
        ordering = ['fecha_vencimiento', 'id']

    @property
    def estado_efectivo(self):
        """activa → vigente / por_vencer (30 días) / vencida; reclamada y anulada se respetan."""
        from django.utils import timezone
        if self.estado != self.Estado.ACTIVA:
            return self.estado
        hoy = timezone.localdate()
        if self.fecha_vencimiento < hoy:
            return 'vencida'
        return 'por_vencer' if (self.fecha_vencimiento - hoy).days <= 30 else 'vigente'

    def __str__(self):
        return f'Garantía {self.producto_id} · venta {self.venta_id}'


class CuponDescuento(models.Model):
    empresa = models.ForeignKey('tenants.Empresa', on_delete=models.CASCADE)
    codigo = models.CharField('Código', max_length=40)
    porcentaje = models.DecimalField(max_digits=5, decimal_places=2, default=0)
    valor_fijo = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    compra_minima = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    descuento_maximo = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True)
    inicia_en = models.DateTimeField('Válido desde', null=True, blank=True)
    max_usos_cliente = models.PositiveIntegerField('Límite por documento', null=True, blank=True)
    producto = models.ForeignKey('inventory.Product', on_delete=models.PROTECT, null=True, blank=True)
    categoria = models.ForeignKey('inventory.Category', on_delete=models.PROTECT, null=True, blank=True)
    activo = models.BooleanField(default=True)
    vence_en = models.DateTimeField('Vence el', null=True, blank=True)
    max_usos = models.PositiveIntegerField('Límite de usos', null=True, blank=True)
    usos = models.PositiveIntegerField(default=0, editable=False)

    class Meta:
        verbose_name = 'cupón de descuento'
        verbose_name_plural = 'cupones de descuento'
        constraints = [
            models.UniqueConstraint(fields=['empresa', 'codigo'], name='sales_cupon_codigo_empresa'),
            models.CheckConstraint(
                condition=(models.Q(porcentaje__gte=Decimal('0.01'), porcentaje__lte=Decimal('99.99'), valor_fijo=0)
                           | models.Q(porcentaje=0, valor_fijo__gt=0)),
                name='sales_cupon_importe_valido',
            ),
        ]

    def clean(self):
        from django.core.exceptions import ValidationError
        from .cupones import normalizar_codigo

        try:
            self.codigo = normalizar_codigo(self.codigo)
        except ValueError as exc:
            raise ValidationError({'codigo': str(exc)}) from exc
        if not self.codigo:
            raise ValidationError({'codigo': 'Ingresa un código.'})
        if not (
            self.valor_fijo == 0 and Decimal('0.01') <= (self.porcentaje or 0) <= Decimal('99.99')
            or self.porcentaje == 0 and (self.valor_fijo or 0) > 0
        ):
            raise ValidationError('Indica un porcentaje de 0,01 a 99,99 o un valor fijo positivo.')
        if (self.compra_minima or 0) < 0 or self.descuento_maximo is not None and self.descuento_maximo <= 0:
            raise ValidationError('La compra mínima y el tope deben ser importes válidos.')
        if self.inicia_en and self.vence_en and self.inicia_en >= self.vence_en:
            raise ValidationError('La vigencia debe terminar después de la fecha de inicio.')
        for campo in ('producto', 'categoria'):
            objeto = getattr(self, campo, None)
            if objeto and objeto.empresa_id != self.empresa_id:
                raise ValidationError({campo: 'Selecciona un registro de la empresa del cupón.'})

    def __str__(self):
        return self.codigo

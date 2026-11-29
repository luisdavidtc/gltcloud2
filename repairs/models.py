"""
Modelos de la app repairs (Servicio Técnico).

Define la orden de servicio (RepairOrder) y los repuestos usados
en la reparación (RepairPart).

Auditoría de arquitectura multiempresa: `RepairOrder.empresa` se agregó
con el mismo patrón seguro de 3 pasos (nullable -> backfill -> NOT
NULL); ver repairs/migrations/0006, 0007, 0008. `RepairPart` y
`RepairEvidence` no tienen su propio campo `empresa`: siempre se
accede a través de `orden` (`RepairPart.orden.empresa`), heredan el
aislamiento de su padre. `token_publico` (usado en el QR de consulta
pública, sin login) sigue único de forma global a propósito: es un
UUID no adivinable, no necesita distinguir empresa para ser seguro.
"""

import uuid
from decimal import Decimal

from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models

from clients.models import Client
from inventory.models import Product, TipoIVA

IVA_POR_DEFECTO = Decimal('19.00')


def iva_incluido(total, porcentaje):
    base = (total / (1 + porcentaje / Decimal('100'))).quantize(Decimal('0.01'))
    return total - base



class TecnicoServicio(models.Model):
    empresa = models.ForeignKey('tenants.Empresa', on_delete=models.CASCADE)
    nombre = models.CharField('Nombre', max_length=150)
    porcentaje = models.DecimalField('Comisión (%)', max_digits=5, decimal_places=2,
                                    validators=[MinValueValidator(0), MaxValueValidator(100)])
    categoria = models.ForeignKey('inventory.Category', on_delete=models.PROTECT,
                                  verbose_name='Categoría comisionable')
    activo = models.BooleanField('Activo', default=True)

    class Meta:
        ordering = ('nombre', 'pk')
        constraints = [
            models.UniqueConstraint(fields=('empresa', 'nombre'), name='tecnico_servicio_nombre_empresa'),
        ]

    def __str__(self):
        return self.nombre

    def save(self, *args, **kwargs):
        campos = kwargs.get('update_fields')
        if campos is None or 'nombre' in campos:
            self.nombre = self.nombre.upper()
        super().save(*args, **kwargs)


class LiquidacionComision(models.Model):
    tecnico = models.ForeignKey(TecnicoServicio, on_delete=models.PROTECT, related_name='liquidaciones')
    nombre_tecnico = models.CharField(max_length=150)
    fecha = models.DateField()
    registrado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    metodo = models.ForeignKey('company.PaymentMethod', on_delete=models.PROTECT, null=True)
    nombre_metodo = models.CharField(max_length=150, blank=True)
    bruto = models.DecimalField(max_digits=16, decimal_places=2)
    descuento = models.DecimalField(max_digits=16, decimal_places=2)
    neto = models.DecimalField(max_digits=16, decimal_places=2)
    asiento = models.OneToOneField('accounting.AsientoContable', on_delete=models.PROTECT, null=True)
    movimiento_caja = models.OneToOneField('cashregister.CashMovement', on_delete=models.PROTECT, null=True)
    movimiento_banco = models.OneToOneField('company.MovimientoMetodoPago', on_delete=models.PROTECT, null=True)

    @property
    def numero(self):
        return f'COM-{self.pk:06d}'


class ComisionReparacion(models.Model):
    orden = models.OneToOneField('RepairOrder', on_delete=models.PROTECT, related_name='comision')
    tecnico = models.ForeignKey(TecnicoServicio, on_delete=models.PROTECT, related_name='comisiones')
    categoria = models.CharField(max_length=150)
    porcentaje = models.DecimalField(max_digits=5, decimal_places=2)
    base = models.DecimalField(max_digits=14, decimal_places=2)
    valor = models.DecimalField(max_digits=14, decimal_places=2)
    liquidacion = models.ForeignKey(LiquidacionComision, on_delete=models.PROTECT, null=True,
                                    related_name='comisiones')


class DescuentoComision(models.Model):
    liquidacion = models.ForeignKey(LiquidacionComision, on_delete=models.PROTECT, related_name='descuentos')
    comision = models.ForeignKey(ComisionReparacion, on_delete=models.PROTECT, related_name='descuentos')
    valor = models.DecimalField(max_digits=14, decimal_places=2)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=('liquidacion', 'comision'), name='descuento_comision_por_liquidacion'),
        ]


class RepairOrder(models.Model):
    """Orden de servicio técnico / reparación."""

    class Estado(models.TextChoices):
        RECIBIDO = 'recibido', 'Recibido'
        DIAGNOSTICO = 'diagnostico', 'En diagnóstico'
        ESPERANDO_REPUESTOS = 'esperando_repuestos', 'Esperando repuestos'
        EN_REPARACION = 'en_reparacion', 'En reparación'
        REPARADO = 'reparado', 'Reparado'
        ENTREGADO = 'entregado', 'Entregado'
        CANCELADO = 'cancelado', 'Cancelado'

    # Transiciones de estado permitidas (workflow)
    TRANSICIONES = {
        Estado.RECIBIDO: [Estado.DIAGNOSTICO, Estado.ENTREGADO, Estado.CANCELADO],
        Estado.DIAGNOSTICO: [Estado.ESPERANDO_REPUESTOS, Estado.EN_REPARACION, Estado.ENTREGADO, Estado.CANCELADO],
        Estado.ESPERANDO_REPUESTOS: [Estado.EN_REPARACION, Estado.ENTREGADO, Estado.CANCELADO],
        Estado.EN_REPARACION: [Estado.REPARADO, Estado.ENTREGADO, Estado.CANCELADO],
        Estado.REPARADO: [Estado.ENTREGADO, Estado.CANCELADO],
        Estado.ENTREGADO: [],
        Estado.CANCELADO: [],
    }

    empresa = models.ForeignKey(
        'tenants.Empresa',
        on_delete=models.CASCADE,
        related_name='ordenes_servicio',
        verbose_name='Empresa',
    )
    numero_orden = models.CharField('Número de orden', max_length=20, unique=True, blank=True)
    token_publico = models.UUIDField(
        'Token de consulta pública',
        default=uuid.uuid4,
        editable=False,
        unique=True,
        help_text=(
            'Identificador no secuencial usado en la URL pública de '
            'consulta (QR). Evita que el cliente pueda adivinar/enumerar '
            'otras órdenes cambiando el número consecutivo en la URL.'
        ),
    )
    cliente = models.ForeignKey(
        Client,
        on_delete=models.PROTECT,
        related_name='ordenes_servicio',
        verbose_name='Cliente',
    )
    tecnico = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name='ordenes_servicio',
        verbose_name='Técnico',
        null=True,
        blank=True,
    )
    tecnico_servicio = models.ForeignKey(
        TecnicoServicio, on_delete=models.PROTECT, null=True, blank=True,
        related_name='ordenes', verbose_name='Técnico',
    )
    costo_directo = models.DecimalField(
        'Costos directos (envío u otros)', max_digits=14, decimal_places=2, default=0, blank=True,
        validators=[MinValueValidator(0)],
    )

    @property
    def nombre_tecnico(self):
        if self.tecnico_servicio_id:
            return self.tecnico_servicio.nombre
        if self.tecnico_id:
            return self.tecnico.get_full_name() or self.tecnico.username
        return ''

    # Catálogo formal de equipos (nuevo). Los campos de texto abajo se
    # conservan por compatibilidad con órdenes históricas y se rellenan
    # automáticamente al elegir un Equipo registrado.
    equipo_registrado = models.ForeignKey(
        'Equipo',
        on_delete=models.SET_NULL,
        related_name='ordenes',
        verbose_name='Equipo registrado',
        null=True,
        blank=True,
    )

    equipo = models.CharField('Equipo', max_length=120)
    marca = models.CharField('Marca', max_length=80, blank=True)
    modelo_equipo = models.CharField('Modelo del equipo', max_length=80, blank=True)
    color = models.CharField('Color', max_length=60, blank=True)
    imei = models.CharField('IMEI 1 / Serial', max_length=60, blank=True)
    imei2 = models.CharField('IMEI 2', max_length=60, blank=True)
    numero_serie = models.CharField('Número de serie', max_length=80, blank=True)
    patron_acceso = models.CharField(
        'Patrón / PIN / Contraseña', max_length=80, blank=True,
        help_text='Dato sensible para desbloquear el equipo durante el diagnóstico. Solo visible dentro del ERP, nunca en la factura ni en la consulta pública.',
    )
    accesorios_entregados = models.CharField(
        'Accesorios entregados', max_length=200, blank=True,
        help_text='Ej: Cargador original, funda, memoria SD...',
    )
    estado_fisico = models.CharField(
        'Estado físico', max_length=200, blank=True,
        help_text='Resumen corto del estado en que llegó el equipo, ej. "Pantalla quebrada".',
    )

    # Checklist rápido del estado físico al recibir el equipo (recepción).
    # Cada campo = "se marcó como dañado/con observación en el checklist".
    chk_pantalla = models.BooleanField('Pantalla', default=False)
    chk_camara = models.BooleanField('Cámara', default=False)
    chk_tapa = models.BooleanField('Tapa / Carcasa', default=False)
    chk_botones = models.BooleanField('Botones', default=False)
    chk_microfono = models.BooleanField('Micrófono', default=False)
    chk_parlante = models.BooleanField('Parlante', default=False)

    falla_reportada = models.TextField('Falla reportada')
    diagnostico = models.TextField('Diagnóstico', blank=True)
    concepto_servicio = models.CharField(
        'Concepto de servicio (para la factura)',
        max_length=200,
        blank=True,
        help_text=(
            'Descripción corta y comercial de lo que se hizo, ej. "Cambio de '
            'pantalla OLED iPhone 13". Es el único concepto que verá el '
            'cliente en la factura cuando el desglose de mano de obra y '
            'repuestos está desactivado (ver Configuración de Empresa → '
            'Ventas). Si se deja en blanco, se genera uno automáticamente '
            'a partir del equipo.'
        ),
    )

    costo_repuestos = models.DecimalField('Costo de repuestos', max_digits=14, decimal_places=2, default=0)
    mano_obra = models.DecimalField('Mano de obra', max_digits=14, decimal_places=2, default=0)
    iva_porcentaje = models.DecimalField('IVA (%)', max_digits=5, decimal_places=2, default=IVA_POR_DEFECTO)
    precios_incluyen_iva = models.BooleanField(default=False, editable=False)
    tipo_iva_mano_obra = models.CharField('IVA de mano de obra', max_length=10, choices=TipoIVA.choices, default=TipoIVA.GRAVADO)
    tipo_iva_estimado = models.CharField('IVA del costo estimado', max_length=10, choices=TipoIVA.choices, default=TipoIVA.GRAVADO)
    iva_valor = models.DecimalField('IVA ($)', max_digits=14, decimal_places=2, default=0)
    total = models.DecimalField('Total', max_digits=14, decimal_places=2, default=0)

    estado = models.CharField('Estado', max_length=25, choices=Estado.choices, default=Estado.RECIBIDO)
    fecha_recepcion = models.DateTimeField('Fecha de recepción', auto_now_add=True)
    fecha_entrega = models.DateTimeField('Fecha de entrega', null=True, blank=True)
    fecha_entrega_prevista = models.DateField('Fecha de entrega prevista', null=True, blank=True)
    hora_entrega_prevista = models.TimeField('Hora de entrega prevista', null=True, blank=True)
    costo_estimado = models.DecimalField('Costo estimado', max_digits=14, decimal_places=2, null=True, blank=True)
    firma_cliente = models.BinaryField(editable=False, null=True)
    firma_nombre = models.CharField(max_length=150, blank=True, editable=False)
    firma_fecha = models.DateTimeField(null=True, editable=False)
    observaciones = models.TextField('Observaciones', blank=True)

    venta = models.OneToOneField(
        'sales.Sale',
        on_delete=models.PROTECT,
        related_name='orden_servicio',
        verbose_name='Venta asociada',
        null=True,
        blank=True,
        help_text=(
            'Venta generada automáticamente al facturar esta orden (ver '
            'RepairOrder.facturar). Al ser OneToOne, su sola presencia '
            'impide que la orden se facture dos veces.'
        ),
    )

    class Meta:
        verbose_name = 'Orden de servicio'
        verbose_name_plural = 'Órdenes de servicio'
        ordering = ['-fecha_recepcion']

    def __str__(self):
        return f'{self.numero_orden} - {self.equipo}'

    @property
    def checklist_danos(self):
        """Lista de etiquetas de los ítems del checklist físico marcados
        como dañados/con observación (usada en la tarjeta resumen del
        formulario y en el detalle de la orden)."""
        etiquetas = {
            'chk_pantalla': 'Pantalla', 'chk_camara': 'Cámara', 'chk_tapa': 'Tapa/Carcasa',
            'chk_botones': 'Botones', 'chk_microfono': 'Micrófono', 'chk_parlante': 'Parlante',
        }
        return [label for campo, label in etiquetas.items() if getattr(self, campo)]

    @property
    def concepto_display(self):
        """Texto de servicio a mostrar en la factura agrupada.

        Usa `concepto_servicio` si el técnico lo escribió; si no, arma un
        texto razonable a partir del equipo/marca/modelo para no dejar la
        factura con una línea vacía.
        """
        if self.concepto_servicio:
            return self.concepto_servicio
        partes = [p for p in (self.equipo, self.marca, self.modelo_equipo) if p]
        return f'Servicio técnico - {" ".join(partes)}' if partes else 'Servicio técnico'

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        # Generar número de orden si no existe (requiere pk)
        if not self.numero_orden:
            self.numero_orden = f'OS-{self.pk:05d}'
            super().save(update_fields=['numero_orden'])

    def get_public_status_url(self):
        """Devuelve la ruta relativa de la página pública de consulta.

        Usa `token_publico` (no el pk ni `numero_orden`) para que la URL
        no sea adivinable. Se combina con el dominio en las vistas
        mediante `request.build_absolute_uri()` para obtener la URL
        absoluta que se codifica en el QR.
        """
        from django.urls import reverse

        return reverse('repairs:public_order_status', args=[self.token_publico])

    @property
    def tasa_mano_obra(self):
        return self.iva_porcentaje if self.tipo_iva_mano_obra == TipoIVA.GRAVADO else Decimal('0')

    @property
    def iva_estimado(self):
        if self.precios_incluyen_iva and self.costo_estimado is not None and self.tipo_iva_estimado == TipoIVA.GRAVADO:
            return iva_incluido(self.costo_estimado, self.iva_porcentaje)
        return Decimal('0')

    def recalcular(self, guardar=True):
        """Desglosa el IVA de los precios finales o aplica el cálculo de la orden histórica."""
        partes = list(self.repuestos.all())
        costo_repuestos = sum((parte.subtotal for parte in partes), Decimal('0'))
        mano_obra = self.mano_obra or Decimal('0')
        importe = costo_repuestos + mano_obra
        if self.precios_incluyen_iva:
            iva_valor = iva_incluido(mano_obra, self.tasa_mano_obra) + sum(
                (iva_incluido(parte.subtotal, parte.tasa_iva) for parte in partes), Decimal('0'),
            )
            total = importe
        else:
            iva_valor = (importe * self.iva_porcentaje / Decimal('100')).quantize(Decimal('0.01'))
            total = importe + iva_valor

        self.costo_repuestos = costo_repuestos.quantize(Decimal('0.01'))
        self.iva_valor = iva_valor
        self.total = total.quantize(Decimal('0.01'))
        if guardar:
            self.save(update_fields=['costo_repuestos', 'iva_valor', 'total'])

    def transiciones_validas(self):
        """Devuelve la lista de estados a los que puede pasar la orden."""
        return self.TRANSICIONES.get(self.estado, [])

    def puede_transicionar_a(self, nuevo_estado):
        return nuevo_estado in self.TRANSICIONES.get(self.estado, [])

    def facturar(self, usuario, *, credito_post=None):
        """Genera la Venta (módulo Ventas) correspondiente a esta reparación.

        Reutiliza los modelos existentes Sale y SaleItem (no crea un sistema
        nuevo de facturación). La venta incluye:
        - Un ítem por cada repuesto/producto de la orden, con su propio
          nombre, cantidad, precio unitario y subtotal. Si el repuesto
          está vinculado a un Product real del inventario se usa ese
          producto (para conservar el precio de compra real y así calcular
          la ganancia correctamente); si fue cargado solo con descripción
          libre (sin Product), se usa un producto "concepto" propio de
          esa descripción (ver _producto_repuesto_libre), de modo que la
          factura muestre el nombre real del repuesto y no un texto
          genérico.
        - La mano de obra registrada se factura como Reparación general
          si la orden no tiene repuestos.

        No vuelve a descontar stock: el stock de los repuestos ya se
        descontó al agregarlos a la orden (ver repairs.views.order_create).
        Los productos "concepto" no representan inventario físico, así que
        tampoco se les descuenta stock.

        Devuelve la Venta creada. Lanza ValueError si la orden ya fue
        facturada, si no tiene nada que facturar, o si `usuario` no
        tiene una caja abierta en la empresa de la orden (misma regla
        que `sales.views.sale_create`: toda venta debe quedar asociada
        a una sesión de caja abierta).
        """
        from django.db import transaction

        from cashregister import services as cashregister_services
        from sales.models import Sale, SaleItem

        from .comisiones import causar_comision

        if self.venta_id:
            raise ValueError(
                f'La orden {self.numero_orden} ya fue facturada '
                f'(venta {self.venta.numero}).'
            )

        sesion_caja = cashregister_services.caja_abierta_de(usuario, self.empresa)
        if sesion_caja is None:
            raise ValueError('Debe abrir una caja antes de realizar ventas.')

        with transaction.atomic():
            # Bloquea la fila de la orden para que dos clics/solicitudes
            # concurrentes de "Facturar" no generen dos ventas para la
            # misma reparación (protección adicional a la restricción
            # OneToOne de la base de datos).
            orden = RepairOrder.objects.select_for_update().get(pk=self.pk)
            if orden.venta_id:
                raise ValueError(
                    f'La orden {orden.numero_orden} ya fue facturada '
                    f'(venta {orden.venta.numero}).'
                )

            tecnico = None
            if orden.tecnico_servicio_id:
                tecnico = TecnicoServicio.objects.select_for_update().select_related('categoria').get(
                    pk=orden.tecnico_servicio_id, empresa=orden.empresa,
                )

            # Se vuelve a verificar aquí (no solo arriba) por si la caja se
            # cerró justo mientras se bloqueaba la fila de la orden.
            sesion_caja = cashregister_services.caja_abierta_de(usuario, orden.empresa)
            if sesion_caja is None:
                raise ValueError('Debe abrir una caja antes de realizar ventas.')

            if orden.estado == orden.Estado.CANCELADO:
                raise ValueError('No se puede facturar una orden cancelada.')
            repuestos = list(orden.repuestos.select_related('producto').all())
            if not repuestos and orden.mano_obra <= 0:
                raise ValueError('La orden no tiene mano de obra ni repuestos para facturar.')

            venta = Sale(
                empresa=orden.empresa,
                cliente=orden.cliente,
                vendedor=usuario,
                sesion_caja=sesion_caja,
                estado=Sale.Estado.COMPLETADA,
                iva_porcentaje=orden.iva_porcentaje,
                observaciones=(
                    f'Generada automáticamente desde la orden de servicio '
                    f'{orden.numero_orden}.'
                ),
            )
            venta.save()
            venta.asignar_numero_factura()

            if orden.mano_obra > 0:
                codigo_mo = 'SERV-MANO-OBRA' if repuestos else 'SERV-REPARACION-GENERAL'
                producto_mo = _producto_servicio(
                    empresa=orden.empresa,
                    codigo=f'{codigo_mo}-{orden.tipo_iva_mano_obra.upper()}' if orden.precios_incluyen_iva else codigo_mo,
                    nombre='Mano de obra técnica' if repuestos else 'Reparación general',
                    tipo_iva=orden.tipo_iva_mano_obra if orden.precios_incluyen_iva else None,
                )
                SaleItem.objects.create(
                    venta=venta,
                    producto=producto_mo,
                    cantidad=1,
                    precio_unitario=orden.mano_obra,
                    precio_compra=Decimal('0'),
                    iva_porcentaje=orden.tasa_mano_obra if orden.precios_incluyen_iva else 0,
                )

            for parte in repuestos:
                if parte.producto_id:
                    producto_item = parte.producto
                    precio_compra = parte.costo_unitario
                    if precio_compra is None:
                        disponibilidad = parte.producto.disponibilidad.filter(empresa=orden.empresa).first()
                        precio_compra = costo_repuesto(parte.producto, disponibilidad)
                else:
                    producto_item = _producto_repuesto_libre(
                        empresa=orden.empresa,
                        descripcion=parte.descripcion,
                    )
                    precio_compra = Decimal('0')

                SaleItem.objects.create(
                    venta=venta,
                    producto=producto_item,
                    cantidad=parte.cantidad,
                    precio_unitario=parte.precio_unitario,
                    precio_compra=precio_compra,
                    iva_porcentaje=(
                        parte.tasa_iva if orden.precios_incluyen_iva else
                        (producto_item.impuesto_venta_porcentaje
                         if parte.producto_id and producto_item.tipo_iva_venta == TipoIVA.GRAVADO else 0)
                    ),
                )

            venta.recalcular()

            if credito_post is not None:
                from creditos.services import registrar_venta_financiada

                registrar_venta_financiada(venta, orden.empresa, usuario, credito_post)
            else:
                from company.models import PaymentMethod
                from sales.models import SalePayment

                metodo = PaymentMethod.activos_de(orden.empresa).filter(codigo='efectivo').first()
                if metodo is None:
                    raise ValueError('Configura un método de pago activo con código «efectivo» para facturar la reparación.')
                SalePayment.objects.create(venta=venta, metodo_pago=metodo, valor=venta.total)

            cashregister_services.registrar_venta_en_caja(venta)

            orden.venta = venta
            orden.save(update_fields=['venta'])
            if tecnico is not None:
                causar_comision(orden, tecnico, bool(repuestos))
            self.venta = venta

        return venta


def costo_repuesto(producto, disponibilidad):
    if disponibilidad is not None:
        return disponibilidad.costo_promedio or disponibilidad.precio_compra
    return producto.precio_compra


def _producto_servicio(empresa, codigo, nombre, *, tipo_iva=None):
    """Obtiene (o crea) el producto "concepto" usado para representar
    conceptos de servicio técnico (mano de obra o repuestos sin catálogo)
    como ítems de Venta, reutilizando el modelo Product existente en vez
    de crear un modelo nuevo.

    Se marca con stock=1 y stock_minimo=0 para que nunca aparezca en el
    indicador de "Inventario bajo" del Dashboard (1 > 0), sin necesidad de
    tocar esa consulta. No se le descuenta stock al facturar, ya que no
    representa una unidad física de inventario.

    Recibe `empresa` explícita (la misma de la `RepairOrder` que se está
    facturando, ver `RepairOrder.facturar`) en vez de resolverla por su
    cuenta: así el producto-concepto generado queda en la empresa
    correcta incluso si en el futuro hay más de una operando a la vez,
    en vez de depender de la resolución temporal de "empresa actual" que
    usan las vistas (`tenant_utils.py`).
    """
    from inventory.models import Category, Product

    categoria, _ = Category.obtener_o_crear(
        empresa=empresa,
        nombre='Servicios Técnicos',
        defaults={'descripcion': 'Conceptos de servicio técnico facturables (no son inventario físico).'},
    )
    producto, _ = Product.objects.get_or_create(
        empresa=empresa,
        codigo=codigo,
        defaults={
            'nombre': nombre,
            'categoria': categoria,
            'descripcion': 'Producto concepto generado automáticamente por la integración Servicio Técnico → Ventas.',
            'precio_compra': Decimal('0'),
            'precio_venta': Decimal('0'),
            'stock': 1,
            'stock_minimo': 0,
            **({'tipo_iva_venta': tipo_iva,
                'impuesto_venta_porcentaje': IVA_POR_DEFECTO if tipo_iva == TipoIVA.GRAVADO else 0}
               if tipo_iva else {}),
        },
    )
    return producto


def _producto_repuesto_libre(empresa, descripcion):
    """Producto "concepto" para un repuesto cargado solo con descripción
    libre (sin Product de inventario), de modo que en la venta aparezca
    con su propio nombre.

    Reutiliza `_producto_servicio` (misma categoría "Servicios Técnicos",
    mismo criterio de stock) y deriva el código de la descripción
    (normalizando solo espacios) para que la misma descripción reutilice
    siempre el mismo producto en vez de crear uno nuevo en cada
    facturación — así no se duplican registros. Estos productos no tienen
    `ProductoEmpresa`, por lo que no aparecen en el POS ni en el
    inventario.
    """
    import hashlib

    nombre = ' '.join((descripcion or '').split()) or 'Repuesto'
    nombre = nombre[:150]
    huella = hashlib.sha1(nombre.encode('utf-8')).hexdigest()[:12].upper()
    return _producto_servicio(
        empresa=empresa,
        codigo=f'SERV-REP-{huella}',
        nombre=nombre,
    )


class RepairPart(models.Model):
    """Repuesto utilizado en una orden de servicio."""

    orden = models.ForeignKey(
        RepairOrder,
        on_delete=models.CASCADE,
        related_name='repuestos',
        verbose_name='Orden',
    )
    producto = models.ForeignKey(
        Product,
        on_delete=models.SET_NULL,
        related_name='repuestos_usados',
        verbose_name='Producto / Repuesto',
        null=True,
        blank=True,
    )
    descripcion = models.CharField('Descripción', max_length=200)
    cantidad = models.PositiveIntegerField('Cantidad', default=1)
    costo_unitario = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    precio_unitario = models.DecimalField('Precio unitario', max_digits=12, decimal_places=2, default=0)
    subtotal = models.DecimalField('Subtotal', max_digits=14, decimal_places=2, default=0)
    iva_porcentaje = models.DecimalField(max_digits=5, decimal_places=2, null=True, editable=False)

    @property
    def tasa_iva(self):
        if self.iva_porcentaje is not None:
            return self.iva_porcentaje
        if self.producto_id and self.producto.tipo_iva_venta == TipoIVA.GRAVADO:
            return self.producto.impuesto_venta_porcentaje
        return Decimal('0')

    class Meta:
        verbose_name = 'Repuesto'
        verbose_name_plural = 'Repuestos'

    def __str__(self):
        return f'{self.cantidad} x {self.descripcion}'

    def calcular_subtotal(self):
        self.subtotal = (self.precio_unitario * self.cantidad).quantize(Decimal('0.01'))
        return self.subtotal

    def save(self, *args, **kwargs):
        if self._state.adding and self.iva_porcentaje is None and self.orden.precios_incluyen_iva:
            self.iva_porcentaje = self.tasa_iva
        self.calcular_subtotal()
        super().save(*args, **kwargs)


class RepairEvidence(models.Model):
    """Evidencia fotográfica de una orden de servicio.

    Cada foto tiene una visibilidad: 'cliente' (aparece también en la
    página pública de consulta / QR) o 'interna' (solo visible dentro
    del ERP para el personal de la empresa).
    """

    class Visibilidad(models.TextChoices):
        CLIENTE = 'cliente', 'Visible para el cliente'
        INTERNA = 'interna', 'Solo interno (empresa)'

    orden = models.ForeignKey(
        RepairOrder,
        on_delete=models.CASCADE,
        related_name='evidencias',
        verbose_name='Orden',
    )
    imagen = models.ImageField('Imagen', upload_to='servicio/evidencias/%Y/%m/')
    visibilidad = models.CharField(
        'Visibilidad',
        max_length=10,
        choices=Visibilidad.choices,
        default=Visibilidad.INTERNA,
    )
    descripcion = models.CharField('Descripción', max_length=200, blank=True)
    subida_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        related_name='evidencias_subidas',
        verbose_name='Subido por',
        null=True,
        blank=True,
    )
    fecha_subida = models.DateTimeField('Fecha de subida', auto_now_add=True)

    class Meta:
        verbose_name = 'Evidencia fotográfica'
        verbose_name_plural = 'Evidencias fotográficas'
        ordering = ['-fecha_subida']

    def __str__(self):
        return f'Evidencia de {self.orden.numero_orden} ({self.get_visibilidad_display()})'


class Equipo(models.Model):
    """Equipo del cliente (celular, laptop, etc.) con historial de servicio.

    Validación de serie/IMEI única por empresa cuando el valor no está vacío.
    """

    class Estado(models.TextChoices):
        ACTIVO = 'activo', 'Activo'
        EN_REPARACION = 'en_reparacion', 'En reparación'
        ENTREGADO = 'entregado', 'Entregado'
        FUERA_SERVICIO = 'fuera_servicio', 'Fuera de servicio'

    empresa = models.ForeignKey(
        'tenants.Empresa', on_delete=models.CASCADE, related_name='equipos',
    )
    cliente = models.ForeignKey(
        Client, on_delete=models.PROTECT, related_name='equipos',
    )
    tipo = models.CharField('Tipo', max_length=80, help_text='Ej: Celular, Tablet, Laptop')
    marca = models.CharField('Marca', max_length=80, blank=True)
    modelo = models.CharField('Modelo', max_length=80, blank=True)
    color = models.CharField('Color', max_length=60, blank=True)
    numero_serie = models.CharField('Número de serie', max_length=80, blank=True, db_index=True)
    imei = models.CharField('IMEI 1', max_length=60, blank=True, db_index=True)
    imei2 = models.CharField('IMEI 2', max_length=60, blank=True)
    caracteristicas = models.TextField('Características', blank=True)
    foto = models.ImageField('Fotografía', upload_to='servicio/equipos/%Y/%m/', blank=True, null=True)
    estado = models.CharField(
        'Estado', max_length=20, choices=Estado.choices, default=Estado.ACTIVO, db_index=True,
    )
    venta_origen = models.ForeignKey(
        'sales.Sale', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='equipos_registrados', verbose_name='Venta de origen',
    )
    notas = models.TextField('Notas', blank=True)
    creado = models.DateTimeField(auto_now_add=True)
    actualizado = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Equipo'
        verbose_name_plural = 'Equipos'
        ordering = ['-creado']
        constraints = [
            models.UniqueConstraint(
                fields=['empresa', 'numero_serie'],
                condition=models.Q(numero_serie__gt=''),
                name='uniq_equipo_serie_empresa',
            ),
            models.UniqueConstraint(
                fields=['empresa', 'imei'],
                condition=models.Q(imei__gt=''),
                name='uniq_equipo_imei_empresa',
            ),
        ]

    def __str__(self):
        partes = [p for p in (self.tipo, self.marca, self.modelo) if p]
        base = ' '.join(partes) or 'Equipo'
        if self.numero_serie:
            return f'{base} ({self.numero_serie})'
        if self.imei:
            return f'{base} (IMEI {self.imei})'
        return base

    @property
    def etiqueta(self):
        return str(self)


class RepairIntervention(models.Model):
    """Historial de intervenciones / seguimiento de una orden de servicio."""

    orden = models.ForeignKey(
        RepairOrder, on_delete=models.CASCADE, related_name='intervenciones',
    )
    usuario = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='intervenciones_servicio',
    )
    estado_anterior = models.CharField(max_length=25, blank=True)
    estado_nuevo = models.CharField(max_length=25, blank=True)
    nota = models.TextField('Nota / seguimiento')
    fecha = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = 'Intervención'
        verbose_name_plural = 'Intervenciones'
        ordering = ['-fecha']

    def __str__(self):
        return f'{self.orden_id} · {self.fecha:%d/%m/%Y %H:%M}'


class GarantiaServicio(models.Model):
    """Garantía asociada a equipo, orden de servicio y/o venta.

    Complementa `sales.GarantiaVenta` (garantía por ítem de venta) con
    cobertura de servicio técnico y equipos del cliente.
    """

    class Origen(models.TextChoices):
        SERVICIO = 'servicio', 'Servicio técnico'
        VENTA = 'venta', 'Venta de equipo'
        REPUESTO = 'repuesto', 'Repuesto'
        OTRO = 'otro', 'Otro'

    class Estado(models.TextChoices):
        ACTIVA = 'activa', 'Activa'
        RECLAMADA = 'reclamada', 'Reclamada'
        APROBADA = 'aprobada', 'Reclamo aprobado'
        RECHAZADA = 'rechazada', 'Reclamo rechazado'
        ANULADA = 'anulada', 'Anulada'
        VENCIDA = 'vencida', 'Vencida'

    empresa = models.ForeignKey(
        'tenants.Empresa', on_delete=models.CASCADE, related_name='garantias_servicio',
    )
    cliente = models.ForeignKey(
        Client, on_delete=models.PROTECT, related_name='garantias_servicio',
    )
    equipo = models.ForeignKey(
        Equipo, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='garantias',
    )
    orden = models.ForeignKey(
        RepairOrder, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='garantias',
    )
    venta = models.ForeignKey(
        'sales.Sale', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='garantias_servicio',
    )
    origen = models.CharField(max_length=20, choices=Origen.choices, default=Origen.SERVICIO)
    fecha_inicio = models.DateField('Inicio')
    fecha_vencimiento = models.DateField('Vencimiento')
    cobertura = models.CharField('Cobertura', max_length=200, blank=True)
    condiciones = models.TextField('Condiciones', blank=True)
    estado = models.CharField(
        max_length=20, choices=Estado.choices, default=Estado.ACTIVA, db_index=True,
    )
    reclamo_detalle = models.TextField('Detalle del reclamo', blank=True)
    reclamo_resolucion = models.TextField('Resolución del reclamo', blank=True)
    reclamo_fecha = models.DateTimeField(null=True, blank=True)
    creada_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='garantias_servicio_creadas',
    )
    creada = models.DateTimeField(auto_now_add=True)
    actualizada = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Garantía de servicio'
        verbose_name_plural = 'Garantías de servicio'
        ordering = ['fecha_vencimiento', '-creada']

    def __str__(self):
        return f'Garantía {self.pk} · {self.cliente} · vence {self.fecha_vencimiento}'

    @property
    def estado_efectivo(self):
        from django.utils import timezone
        if self.estado in (
            self.Estado.RECLAMADA, self.Estado.APROBADA,
            self.Estado.RECHAZADA, self.Estado.ANULADA,
        ):
            return self.estado
        hoy = timezone.localdate()
        if self.fecha_vencimiento < hoy:
            return 'vencida'
        if (self.fecha_vencimiento - hoy).days <= 30:
            return 'por_vencer'
        return 'vigente'

    @property
    def vigente(self):
        return self.estado_efectivo in ('vigente', 'por_vencer')

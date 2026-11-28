"""
Modelos del módulo Créditos.

Una venta confirmada en el POS con la opción "Venta a crédito" genera un
`Credito` (cuenta por cobrar al cliente, equivalente de cartera). Los
pagos posteriores se registran como `AbonoCredito`. No se modifica ningún
modelo existente: `Credito` se enlaza 1:1 con `sales.Sale` (por eso una
venta nunca puede generar dos cuentas por cobrar) y siempre lleva su
`empresa` (aislamiento multiempresa).

Estado de la deuda: se calcula a partir de los saldos (propiedad
`estado_deuda`), no se guarda aparte, para que nunca quede desfasado:
pendiente (sin pagos), parcial (con abonos y saldo > 0), vencido (saldo
> 0 y fecha de vencimiento pasada), pagado (saldo = 0) o anulado.
"""

import datetime
from decimal import Decimal

from django.conf import settings
from django.db import models
from django.utils import timezone


class Credito(models.Model):
    class Tipo(models.TextChoices):
        CREDITO = 'credito', 'Crédito'
        PLAN_SEPARE = 'plan_separe', 'Plan separe'

    class Estado(models.TextChoices):
        ACTIVO = 'activo', 'Activo'
        PAGADO = 'pagado', 'Pagado'
        ANULADO = 'anulado', 'Anulado'

    empresa = models.ForeignKey('tenants.Empresa', on_delete=models.CASCADE, related_name='creditos')
    venta = models.OneToOneField('sales.Sale', on_delete=models.PROTECT, related_name='credito')
    cliente = models.ForeignKey('clients.Client', on_delete=models.PROTECT, related_name='creditos')
    tipo = models.CharField('Tipo', max_length=12, choices=Tipo.choices, db_index=True)
    estado = models.CharField('Estado', max_length=10, choices=Estado.choices, default=Estado.ACTIVO, db_index=True)
    valor_total = models.DecimalField('Valor total', max_digits=14, decimal_places=2)
    abono_inicial = models.DecimalField('Abono inicial', max_digits=14, decimal_places=2, default=0)
    saldo_pendiente = models.DecimalField('Saldo pendiente', max_digits=14, decimal_places=2)
    fecha_vencimiento = models.DateField('Fecha de vencimiento', null=True, blank=True)
    creado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name='creditos_creados',
    )
    fecha_creacion = models.DateTimeField('Fecha de creación', auto_now_add=True)

    # --- Plan de cuotas (opcional; 0 cuotas = crédito simple de un solo vencimiento) ---
    class Periodicidad(models.TextChoices):
        SEMANAL = 'semanal', 'Semanal'
        QUINCENAL = 'quincenal', 'Quincenal'
        MENSUAL = 'mensual', 'Mensual'

    numero_cuotas = models.PositiveSmallIntegerField('Número de cuotas', default=0)
    periodicidad = models.CharField('Periodicidad', max_length=10, choices=Periodicidad.choices, blank=True)
    monto_financiado = models.DecimalField(
        'Monto financiado', max_digits=14, decimal_places=2, null=True, blank=True,
        help_text='Capital sobre el que se armó el plan de cuotas (saldo al momento de financiar).',
    )
    tasa_interes = models.DecimalField('Interés (% mensual)', max_digits=6, decimal_places=3, default=0)
    tasa_mora = models.DecimalField('Mora (% mensual)', max_digits=6, decimal_places=3, default=0)
    dias_gracia = models.PositiveSmallIntegerField('Días de gracia', default=0)
    fecha_primera_cuota = models.DateField('Primera cuota', null=True, blank=True)
    abonado_previo_plan = models.DecimalField(
        'Abonado antes del plan', max_digits=14, decimal_places=2, default=0,
        help_text='Lo ya pagado (abono inicial + abonos) cuando se armó el plan; lo pagado de las cuotas es '
                  'el total abonado menos esto.',
    )
    interes_total = models.DecimalField(
        'Intereses y mora cargados', max_digits=14, decimal_places=2, default=0,
        help_text='Interés de financiación + mora liquidada. Se suma al saldo pendiente.',
    )

    class Meta:
        verbose_name = 'Crédito'
        verbose_name_plural = 'Créditos'
        ordering = ['-fecha_creacion']
        indexes = [models.Index(fields=['empresa', 'estado'], name='credito_empresa_estado_idx')]

    def __str__(self):
        return f'{self.get_tipo_display()} {self.venta.numero} - {self.cliente.nombre_completo}'

    @property
    def total_abonado(self):
        """Todo lo pagado hasta hoy: abono inicial + abonos posteriores
        (el interés/mora cargados aumentan lo que se debe, no lo abonado)."""
        return self.valor_total + (self.interes_total or Decimal('0')) - self.saldo_pendiente

    @property
    def tiene_plan(self):
        return self.numero_cuotas > 0

    @property
    def total_a_pagar(self):
        """Capital + intereses + mora de todo el crédito."""
        return self.valor_total + (self.interes_total or Decimal('0'))

    @property
    def vencido(self):
        return (
            self.estado == self.Estado.ACTIVO and self.fecha_vencimiento is not None
            and self.fecha_vencimiento < timezone.localdate() and self.saldo_pendiente > Decimal('0')
        )

    @property
    def estado_deuda(self):
        """Código del estado de la deuda: pendiente, parcial, vencido,
        pagado o anulado (ver `ESTADOS_DEUDA`)."""
        if self.estado == self.Estado.ANULADO:
            return 'anulado'
        if self.estado == self.Estado.PAGADO or self.saldo_pendiente <= Decimal('0'):
            return 'pagado'
        if self.vencido:
            return 'vencido'
        if self.total_abonado > Decimal('0'):
            return 'parcial'
        return 'pendiente'

    @property
    def estado_deuda_display(self):
        return ESTADOS_DEUDA.get(self.estado_deuda, self.estado_deuda)

    @property
    def numero_factura_display(self):
        """Factura con su prefijo configurado (ej. FE-000123); si la venta
        es antigua y no tiene consecutivo, se muestra el número interno."""
        venta = self.venta
        if venta.documento_apertura:
            return venta.documento_apertura
        if venta.invoice_number is None:
            return venta.numero
        from company.models import Company, InvoiceSettings
        cfg = InvoiceSettings.objects.filter(company=Company.para_empresa(self.empresa)).first()
        prefijo = (cfg.prefijo_facturacion if cfg else '') or ''
        return f'{prefijo}-{venta.numero_factura}' if prefijo else venta.numero_factura


# Etiquetas de `Credito.estado_deuda` (también usadas como filtro del listado).
ESTADOS_DEUDA = {
    'pendiente': 'Pendiente',
    'parcial': 'Abonado',
    'vencido': 'Vencido',
    'pagado': 'Pagado',
    'anulado': 'Anulado',
}


class AbonoCredito(models.Model):
    credito = models.ForeignKey(Credito, on_delete=models.CASCADE, related_name='abonos')
    metodo_pago = models.ForeignKey('company.PaymentMethod', on_delete=models.PROTECT, related_name='abonos_credito')
    valor = models.DecimalField('Valor', max_digits=14, decimal_places=2)
    observaciones = models.CharField('Observaciones', max_length=255, blank=True)
    registrado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name='abonos_credito',
    )
    sesion_caja = models.ForeignKey(
        'cashregister.CashSession', on_delete=models.PROTECT, null=True, blank=True, related_name='abonos_credito',
    )
    movimiento_caja = models.OneToOneField(
        'cashregister.CashMovement', on_delete=models.PROTECT, null=True, blank=True,
        related_name='abono_credito',
        help_text='Ingreso de caja generado por un abono en efectivo (trazabilidad con el cierre de caja).',
    )
    class TipoPago(models.TextChoices):
        ABONO = 'abono', 'Abono'
        CUOTA = 'cuota', 'Pago de cuota'

    tipo = models.CharField('Tipo de pago', max_length=10, choices=TipoPago.choices, default=TipoPago.ABONO)
    saldo_posterior = models.DecimalField(
        'Saldo después del abono', max_digits=14, decimal_places=2, null=True, blank=True,
    )
    referencia = models.CharField(
        'Referencia', max_length=40, blank=True,
        help_text='Código único del formulario: evita registrar dos veces el mismo abono si se envía dos veces.',
    )
    fecha = models.DateTimeField('Fecha', auto_now_add=True)

    class Meta:
        verbose_name = 'Abono de crédito'
        verbose_name_plural = 'Abonos de crédito'
        ordering = ['fecha', 'id']
        constraints = [
            models.UniqueConstraint(
                fields=['credito', 'referencia'], condition=~models.Q(referencia=''),
                name='unico_abono_credito_por_referencia',
            ),
        ]

    def __str__(self):
        return f'Abono {self.valor} - {self.credito}'


DIAS_PROXIMA = 7  # una cuota "próxima a vencer" vence dentro de este número de días


class CuotaCredito(models.Model):
    """Una cuota del plan de un crédito (fila de la tabla de amortización).

    `valor_pagado` NO se edita a mano: lo recalcula
    `creditos.services.sincronizar_cuotas` a partir del saldo del crédito
    (que es la fuente de verdad y también lo mueven Ingresos y las notas
    crédito), aplicando lo pagado a la cuota más antigua primero.
    """
    credito = models.ForeignKey(Credito, on_delete=models.CASCADE, related_name='cuotas')
    numero = models.PositiveSmallIntegerField('N.º')
    fecha_vencimiento = models.DateField('Vence', db_index=True)
    capital = models.DecimalField('Capital', max_digits=14, decimal_places=2)
    interes = models.DecimalField('Interés', max_digits=14, decimal_places=2, default=0)
    valor_cuota = models.DecimalField('Valor de la cuota', max_digits=14, decimal_places=2)
    saldo_capital = models.DecimalField('Capital restante', max_digits=14, decimal_places=2, default=0)
    mora_cobrada = models.DecimalField('Mora liquidada', max_digits=14, decimal_places=2, default=0)
    mora_liquidada_hasta = models.DateField('Mora liquidada hasta', null=True, blank=True)
    valor_pagado = models.DecimalField('Pagado', max_digits=14, decimal_places=2, default=0)
    fecha_pago = models.DateField('Fecha de pago completo', null=True, blank=True)

    class Meta:
        verbose_name = 'Cuota de crédito'
        verbose_name_plural = 'Cuotas de crédito'
        ordering = ['credito_id', 'numero']
        constraints = [
            models.UniqueConstraint(fields=['credito', 'numero'], name='unica_cuota_por_credito_numero'),
        ]

    def __str__(self):
        return f'Cuota {self.numero}/{self.credito.numero_cuotas} - {self.credito}'

    @property
    def total_cuota(self):
        """Cuota + mora ya liquidada."""
        return self.valor_cuota + (self.mora_cobrada or Decimal('0'))

    @property
    def saldo(self):
        return max(Decimal('0'), self.total_cuota - (self.valor_pagado or Decimal('0')))

    @property
    def pagada(self):
        return self.saldo <= Decimal('0')

    @property
    def base_mora(self):
        """Capital+interés de la cuota que sigue sin pagar (sobre esto corre
        la mora; el pago cubre primero la mora ya liquidada)."""
        pagado_capital = max(Decimal('0'), (self.valor_pagado or Decimal('0')) - (self.mora_cobrada or Decimal('0')))
        return max(Decimal('0'), self.valor_cuota - pagado_capital)

    @property
    def dias_atraso(self):
        if self.pagada:
            return 0
        return max(0, (timezone.localdate() - self.fecha_vencimiento).days)

    @property
    def estado(self):
        """pagada | vencida | por_vencer | pendiente | anulada."""
        if self.credito.estado == Credito.Estado.ANULADO:
            return 'anulada'
        if self.pagada:
            return 'pagada'
        hoy = timezone.localdate()
        if self.fecha_vencimiento < hoy:
            return 'vencida'
        if self.fecha_vencimiento <= hoy + datetime.timedelta(days=DIAS_PROXIMA):
            return 'por_vencer'
        return 'pendiente'

    @property
    def estado_display(self):
        return ESTADOS_CUOTA.get(self.estado, self.estado)


ESTADOS_CUOTA = {
    'pendiente': 'Pendiente',
    'por_vencer': 'Por vencer',
    'vencida': 'Vencida',
    'pagada': 'Pagada',
    'anulada': 'Anulada',
}


class MovimientoCredito(models.Model):
    """Bitácora inmutable de los eventos propios del crédito que no son un
    abono (los abonos viven en `AbonoCredito`, las notas en `sales.NotaVenta`):
    creación, plan de cuotas con su interés, mora liquidada y anulación."""

    class Tipo(models.TextChoices):
        CREACION = 'creacion', 'Crédito registrado'
        PLAN = 'plan', 'Plan de cuotas'
        MORA = 'mora', 'Mora liquidada'
        ANULACION = 'anulacion', 'Crédito anulado'

    credito = models.ForeignKey(Credito, on_delete=models.CASCADE, related_name='movimientos')
    tipo = models.CharField('Tipo', max_length=12, choices=Tipo.choices)
    valor = models.DecimalField('Valor', max_digits=14, decimal_places=2, default=0)
    saldo_posterior = models.DecimalField('Saldo posterior', max_digits=14, decimal_places=2, null=True, blank=True)
    detalle = models.CharField('Detalle', max_length=255, blank=True)
    usuario = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name='movimientos_credito',
    )
    fecha = models.DateTimeField('Fecha', auto_now_add=True)

    class Meta:
        verbose_name = 'Movimiento de crédito'
        verbose_name_plural = 'Movimientos de crédito'
        ordering = ['fecha', 'id']

    def __str__(self):
        return f'{self.get_tipo_display()} {self.valor} - {self.credito}'

"""Modelos de los módulos Ingresos (dinero recibido de clientes) y Egresos (gastos).

Principios (ver ingresos_egresos/services.py):

* Esta app NO duplica libros: el dinero se mueve con los mecanismos que ya
  existen. Efectivo -> `cashregister.CashMovement` en la caja abierta de quien
  registra; cualquier otro método -> libro del método (`company.tesoreria`).
  Cada documento guarda un enlace 1:1 al movimiento que generó, así nunca se
  registra dos veces y siempre se puede rastrear.
* Un documento confirmado jamás se borra: se ANULA con motivo, y la anulación
  genera movimientos compensatorios (ajuste en caja / contraasiento en el libro
  del método / reverso de saldos). Ver `anular_ingreso` y `anular_gasto`.
* `corrige` enlaza un documento nuevo con el anulado al que reemplaza.
"""

from decimal import Decimal

from django.conf import settings
from django.db import models
from django.db.models import Q

from core.history import AuditedHistoricalRecords


class Estado(models.TextChoices):
    CONFIRMADO = 'confirmado', 'Confirmado'
    ANULADO = 'anulado', 'Anulado'


class _Documento(models.Model):
    """Campos comunes de ingresos y gastos (clase abstracta)."""

    empresa = models.ForeignKey('tenants.Empresa', on_delete=models.CASCADE, related_name='+')
    numero = models.CharField('Número', max_length=20, blank=True, db_index=True)
    metodo_pago = models.ForeignKey('company.PaymentMethod', on_delete=models.PROTECT, related_name='+')
    valor = models.DecimalField('Valor', max_digits=14, decimal_places=2)
    fecha = models.DateField('Fecha', db_index=True)
    observaciones = models.TextField('Observaciones', blank=True)
    estado = models.CharField('Estado', max_length=12, choices=Estado.choices, default=Estado.CONFIRMADO, db_index=True)

    # Trazabilidad con caja / tesorería (1:1 => un movimiento nunca se enlaza a dos documentos).
    sesion_caja = models.ForeignKey('cashregister.CashSession', on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    movimiento_caja = models.OneToOneField('cashregister.CashMovement', on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    movimiento_metodo = models.OneToOneField('company.MovimientoMetodoPago', on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    reverso_caja = models.OneToOneField('cashregister.CashMovement', on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    reverso_metodo = models.OneToOneField('company.MovimientoMetodoPago', on_delete=models.PROTECT, null=True, blank=True, related_name='+')

    referencia = models.CharField(
        'Referencia', max_length=40, blank=True,
        help_text='Código único del formulario: evita registrar dos veces el mismo documento si se envía dos veces.',
    )
    registrado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    fecha_registro = models.DateTimeField('Registrado', auto_now_add=True)
    anulado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    fecha_anulacion = models.DateTimeField('Anulado', null=True, blank=True)
    motivo_anulacion = models.CharField('Motivo de anulación', max_length=255, blank=True)

    class Meta:
        abstract = True
        ordering = ['-fecha', '-id']

    @property
    def anulado(self):
        return self.estado == Estado.ANULADO


class IngresoCliente(_Documento):
    """Dinero recibido de un cliente: se aplica a deudas (cuentas por cobrar) y/o
    queda como saldo a favor. `valor == valor_aplicado + valor_saldo_favor`."""

    cliente = models.ForeignKey('clients.Client', on_delete=models.PROTECT, related_name='ingresos')
    concepto = models.CharField('Concepto', max_length=150)
    valor_aplicado = models.DecimalField('Aplicado a deudas', max_digits=14, decimal_places=2, default=0)
    valor_saldo_favor = models.DecimalField('Abonado a saldo a favor', max_digits=14, decimal_places=2, default=0)
    corrige = models.ForeignKey('self', on_delete=models.PROTECT, null=True, blank=True, related_name='correcciones')
    historial = AuditedHistoricalRecords()

    class Meta(_Documento.Meta):
        verbose_name = 'Ingreso de cliente'
        verbose_name_plural = 'Ingresos de clientes'
        constraints = [
            models.UniqueConstraint(
                fields=['empresa', 'referencia'], condition=~Q(referencia=''),
                name='unico_ingreso_por_referencia',
            ),
            models.CheckConstraint(condition=Q(valor__gt=0), name='ingreso_valor_positivo'),
        ]

    def __str__(self):
        return f'{self.numero} · {self.cliente.nombre_completo} · {self.valor}'


class AplicacionIngreso(models.Model):
    """Parte de un ingreso aplicada a un crédito (cuenta por cobrar)."""

    ingreso = models.ForeignKey(IngresoCliente, on_delete=models.PROTECT, related_name='aplicaciones')
    credito = models.ForeignKey('creditos.Credito', on_delete=models.PROTECT, related_name='+')
    valor = models.DecimalField('Valor', max_digits=14, decimal_places=2)
    abono = models.OneToOneField('creditos.AbonoCredito', on_delete=models.PROTECT, related_name='+')
    abono_reverso = models.OneToOneField(
        'creditos.AbonoCredito', on_delete=models.PROTECT, null=True, blank=True, related_name='+',
    )

    class Meta:
        verbose_name = 'Aplicación de ingreso a crédito'
        verbose_name_plural = 'Aplicaciones de ingresos a créditos'


class SaldoFavorCliente(models.Model):
    """Saldo a favor vigente de un cliente en una empresa (dinero recibido que
    todavía no se ha aplicado). Solo se modifica mediante `MovimientoSaldoFavor`."""

    empresa = models.ForeignKey('tenants.Empresa', on_delete=models.CASCADE, related_name='+')
    cliente = models.ForeignKey('clients.Client', on_delete=models.PROTECT, related_name='saldos_favor')
    saldo = models.DecimalField('Saldo a favor', max_digits=14, decimal_places=2, default=0)

    class Meta:
        verbose_name = 'Saldo a favor de cliente'
        verbose_name_plural = 'Saldos a favor de clientes'
        constraints = [
            models.UniqueConstraint(fields=['empresa', 'cliente'], name='unico_saldo_favor_por_cliente'),
            models.CheckConstraint(condition=Q(saldo__gte=0), name='saldo_favor_no_negativo'),
        ]


class MovimientoSaldoFavor(models.Model):
    """Libro (solo se agrega) del saldo a favor: de aquí sale el estado de cuenta."""

    class Tipo(models.TextChoices):
        DEPOSITO = 'deposito', 'Ingreso a saldo a favor'
        REVERSO_DEPOSITO = 'reverso_deposito', 'Reverso por anulación de ingreso'
        USO = 'uso', 'Aplicado a una deuda'
        REVERSO_USO = 'reverso_uso', 'Reverso de aplicación'

    SUMAN = ('deposito', 'reverso_uso')

    empresa = models.ForeignKey('tenants.Empresa', on_delete=models.CASCADE, related_name='+')
    cliente = models.ForeignKey('clients.Client', on_delete=models.PROTECT, related_name='movimientos_saldo_favor')
    tipo = models.CharField('Tipo', max_length=20, choices=Tipo.choices)
    valor = models.DecimalField('Valor', max_digits=14, decimal_places=2)
    saldo_posterior = models.DecimalField('Saldo posterior', max_digits=14, decimal_places=2)
    ingreso = models.ForeignKey(IngresoCliente, on_delete=models.PROTECT, null=True, blank=True, related_name='movimientos_saldo')
    credito = models.ForeignKey('creditos.Credito', on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    abono = models.OneToOneField('creditos.AbonoCredito', on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    revierte = models.OneToOneField('self', on_delete=models.PROTECT, null=True, blank=True, related_name='reverso')
    descripcion = models.CharField('Descripción', max_length=255, blank=True)
    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    fecha = models.DateTimeField('Fecha', auto_now_add=True)

    class Meta:
        verbose_name = 'Movimiento de saldo a favor'
        verbose_name_plural = 'Movimientos de saldo a favor'
        ordering = ['fecha', 'id']

    @property
    def con_signo(self):
        return self.valor if self.tipo in self.SUMAN else -self.valor


class CategoriaGasto(models.Model):
    empresa = models.ForeignKey('tenants.Empresa', on_delete=models.CASCADE, related_name='categorias_gasto')
    nombre = models.CharField('Nombre', max_length=80)
    activo = models.BooleanField('Activa', default=True)

    class Meta:
        verbose_name = 'Categoría de gasto'
        verbose_name_plural = 'Categorías de gasto'
        ordering = ['nombre']
        constraints = [models.UniqueConstraint(fields=['empresa', 'nombre'], name='unica_categoria_gasto_por_empresa')]

    def __str__(self):
        return self.nombre


def ruta_comprobante(instance, filename):
    from django.utils import timezone
    hoy = timezone.localdate()
    return f'gastos/comprobantes/{instance.empresa_id}/{hoy:%Y/%m}/{filename}'


class TipoGastoNomina(models.TextChoices):
    ANTICIPO = 'anticipo', 'Anticipo de nómina'
    ADELANTO = 'adelanto', 'Adelanto de nómina'
    LIQUIDACION = 'liquidacion', 'Liquidación de nómina'
    OTRO = 'otro', 'Otro pago a empleado'


class Gasto(_Documento):
    categoria = models.ForeignKey(CategoriaGasto, on_delete=models.PROTECT, related_name='gastos')
    descripcion = models.CharField('Descripción', max_length=200)
    proveedor = models.ForeignKey('providers.Proveedor', on_delete=models.PROTECT, null=True, blank=True, related_name='gastos')
    numero_comprobante = models.CharField('N.º de comprobante / factura', max_length=60, blank=True)
    comprobante = models.FileField('Comprobante', upload_to=ruta_comprobante, blank=True)
    corrige = models.ForeignKey('self', on_delete=models.PROTECT, null=True, blank=True, related_name='correcciones')
    # Integración con Nómina electrónica (opcional)
    empleado = models.ForeignKey(
        'nomina.Empleado', on_delete=models.PROTECT, null=True, blank=True,
        related_name='gastos', verbose_name='Empleado',
    )
    tipo_gasto_nomina = models.CharField(
        'Tipo gasto nómina', max_length=15, choices=TipoGastoNomina.choices,
        blank=True, default='',
    )
    historial = AuditedHistoricalRecords()

    class Meta(_Documento.Meta):
        verbose_name = 'Gasto'
        verbose_name_plural = 'Gastos'
        constraints = [
            models.UniqueConstraint(
                fields=['empresa', 'referencia'], condition=~Q(referencia=''),
                name='unico_gasto_por_referencia',
            ),
            models.CheckConstraint(condition=Q(valor__gt=0), name='gasto_valor_positivo'),
        ]

    def __str__(self):
        return f'{self.numero} · {self.descripcion} · {self.valor}'

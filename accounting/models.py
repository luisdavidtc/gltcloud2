"""Modelos del módulo de Contabilidad.

Incluye:
* Plan de cuentas (PUC colombiano, jerárquico por empresa)
* Períodos contables / fiscales
* Configuración contable por empresa
* Catálogo de impuestos y retenciones

Incluye además asientos contables (partida doble), comprobantes y
conciliación bancaria. Los asientos automáticos desde otros módulos
usan `services.registrar_asiento_desde_origen` (idempotente por origen).
"""

from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q

from core.history import AuditedHistoricalRecords


# ---------------------------------------------------------------------------
# Choices
# ---------------------------------------------------------------------------

class ClaseCuenta(models.TextChoices):
    """Clases del Plan Único de Cuentas (Colombia)."""
    ACTIVO = '1', '1 · Activo'
    PASIVO = '2', '2 · Pasivo'
    PATRIMONIO = '3', '3 · Patrimonio'
    INGRESOS = '4', '4 · Ingresos'
    GASTOS = '5', '5 · Gastos'
    COSTOS_VENTAS = '6', '6 · Costos de ventas'
    COSTOS_PRODUCCION = '7', '7 · Costos de producción o de operación'
    CUENTAS_ORDEN_DEUDORAS = '8', '8 · Cuentas de orden deudoras'
    CUENTAS_ORDEN_ACREEDORAS = '9', '9 · Cuentas de orden acreedoras'


class NaturalezaCuenta(models.TextChoices):
    DEBITO = 'debito', 'Débito'
    CREDITO = 'credito', 'Crédito'


class TipoCuenta(models.TextChoices):
    """Uso operativo de la cuenta (para reportes y asientos futuros)."""
    BALANCE = 'balance', 'Balance (activo / pasivo / patrimonio)'
    RESULTADO = 'resultado', 'Resultado (ingresos / gastos / costos)'
    ORDEN = 'orden', 'Cuentas de orden'


class EstadoPeriodo(models.TextChoices):
    ABIERTO = 'abierto', 'Abierto'
    CERRADO = 'cerrado', 'Cerrado'
    BLOQUEADO = 'bloqueado', 'Bloqueado'


class TipoImpuesto(models.TextChoices):
    IVA = 'iva', 'IVA'
    RETE_FUENTE = 'retefuente', 'Retención en la fuente'
    RETE_IVA = 'reteiva', 'Retención de IVA'
    RETE_ICA = 'reteica', 'Retención de ICA'
    ICA = 'ica', 'ICA'
    OTRO = 'otro', 'Otro'


# ---------------------------------------------------------------------------
# Plan de cuentas
# ---------------------------------------------------------------------------

class CuentaContable(models.Model):
    """Cuenta del plan de cuentas de una empresa (tenant).

    El código sigue la estructura jerárquica del PUC colombiano
    (1 → 11 → 1105 → 110505). La cuenta padre debe compartir el
    prefijo del código hijo.
    """

    empresa = models.ForeignKey(
        'tenants.Empresa', on_delete=models.CASCADE, related_name='cuentas_contables',
    )
    codigo = models.CharField('Código', max_length=20, db_index=True)
    nombre = models.CharField('Nombre', max_length=200)
    descripcion = models.TextField('Descripción', blank=True)
    clase = models.CharField(
        'Clase', max_length=1, choices=ClaseCuenta.choices, db_index=True,
    )
    naturaleza = models.CharField(
        'Naturaleza', max_length=10, choices=NaturalezaCuenta.choices,
    )
    tipo = models.CharField(
        'Tipo', max_length=12, choices=TipoCuenta.choices, default=TipoCuenta.BALANCE,
    )
    padre = models.ForeignKey(
        'self', on_delete=models.PROTECT, null=True, blank=True,
        related_name='hijos', verbose_name='Cuenta padre',
    )
    nivel = models.PositiveSmallIntegerField(
        'Nivel', default=1,
        help_text='1=clase, 2=grupo, 3=cuenta, 4=subcuenta, 5=auxiliar…',
    )
    acepta_movimiento = models.BooleanField(
        'Acepta movimiento', default=False,
        help_text='Solo las cuentas de último nivel (auxiliares) deben aceptar asientos.',
    )
    es_sistema = models.BooleanField(
        'Cuenta de sistema', default=False,
        help_text='Cuentas sembradas del PUC base; no se eliminan.',
    )
    activa = models.BooleanField('Activa', default=True, db_index=True)
    orden = models.PositiveIntegerField('Orden', default=0)
    creado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        null=True, blank=True, related_name='+',
    )
    fecha_creacion = models.DateTimeField(auto_now_add=True)
    fecha_actualizacion = models.DateTimeField(auto_now=True)
    historial = AuditedHistoricalRecords()

    class Meta:
        verbose_name = 'Cuenta contable'
        verbose_name_plural = 'Cuentas contables'
        ordering = ['codigo']
        constraints = [
            models.UniqueConstraint(
                fields=['empresa', 'codigo'],
                name='unica_cuenta_codigo_por_empresa',
            ),
        ]
        indexes = [
            models.Index(fields=['empresa', 'clase', 'activa']),
            models.Index(fields=['empresa', 'codigo']),
        ]

    def __str__(self):
        return f'{self.codigo} · {self.nombre}'

    def clean(self):
        if self.padre_id:
            if self.padre.empresa_id != self.empresa_id:
                raise ValidationError('La cuenta padre debe pertenecer a la misma empresa.')
            if not self.codigo.startswith(self.padre.codigo):
                raise ValidationError(
                    f'El código debe comenzar con el de la cuenta padre ({self.padre.codigo}).'
                )
            if self.pk and self.padre_id == self.pk:
                raise ValidationError('Una cuenta no puede ser padre de sí misma.')
        if self.clase and self.codigo and not self.codigo.startswith(self.clase):
            raise ValidationError(
                f'El código debe iniciar con la clase contable ({self.clase}).'
            )

    def save(self, *args, **kwargs):
        if self.codigo:
            self.codigo = self.codigo.strip()
            if not self.clase and self.codigo:
                self.clase = self.codigo[0]
        if self.padre_id:
            self.nivel = self.padre.nivel + 1
        elif not self.nivel:
            self.nivel = 1
        super().save(*args, **kwargs)

    @property
    def ruta(self):
        partes = [self.nombre]
        p = self.padre
        while p:
            partes.append(p.nombre)
            p = p.padre
        return ' / '.join(reversed(partes))


# ---------------------------------------------------------------------------
# Períodos contables
# ---------------------------------------------------------------------------

class PeriodoContable(models.Model):
    """Período contable mensual de una empresa."""

    empresa = models.ForeignKey(
        'tenants.Empresa', on_delete=models.CASCADE, related_name='periodos_contables',
    )
    anio = models.PositiveSmallIntegerField('Año')
    mes = models.PositiveSmallIntegerField('Mes')  # 1-12
    fecha_inicio = models.DateField('Fecha inicio')
    fecha_fin = models.DateField('Fecha fin')
    estado = models.CharField(
        'Estado', max_length=12, choices=EstadoPeriodo.choices,
        default=EstadoPeriodo.ABIERTO, db_index=True,
    )
    cerrado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        null=True, blank=True, related_name='+',
    )
    fecha_cierre = models.DateTimeField(null=True, blank=True)
    observaciones = models.TextField(blank=True)
    fecha_creacion = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = 'Período contable'
        verbose_name_plural = 'Períodos contables'
        ordering = ['-anio', '-mes']
        constraints = [
            models.UniqueConstraint(
                fields=['empresa', 'anio', 'mes'],
                name='unico_periodo_contable_empresa_anio_mes',
            ),
        ]

    def __str__(self):
        return f'{self.anio}-{self.mes:02d} ({self.get_estado_display()})'

    @property
    def etiqueta(self):
        meses = (
            '', 'Enero', 'Febrero', 'Marzo', 'Abril', 'Mayo', 'Junio',
            'Julio', 'Agosto', 'Septiembre', 'Octubre', 'Noviembre', 'Diciembre',
        )
        return f'{meses[self.mes]} {self.anio}'


# ---------------------------------------------------------------------------
# Configuración contable
# ---------------------------------------------------------------------------

class ConfiguracionContable(models.Model):
    """Parámetros contables por empresa (una fila por tenant)."""

    empresa = models.OneToOneField(
        'tenants.Empresa', on_delete=models.CASCADE, related_name='config_contable',
    )
    # Moneda y redondeo
    moneda = models.CharField('Moneda', max_length=3, default='COP')
    decimales = models.PositiveSmallIntegerField('Decimales monetarios', default=0)
    # Ejercicio fiscal
    anio_fiscal_inicio = models.PositiveSmallIntegerField(
        'Mes de inicio del ejercicio fiscal', default=1,
        help_text='1 = enero (año calendario). En Colombia suele ser 1.',
    )
    # Cuentas por defecto (opcionales; se usan cuando haya asientos automáticos)
    cuenta_caja = models.ForeignKey(
        CuentaContable, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='+', verbose_name='Cuenta de caja general',
    )
    cuenta_banco = models.ForeignKey(
        CuentaContable, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='+', verbose_name='Cuenta bancaria principal',
    )
    cuenta_clientes = models.ForeignKey(
        CuentaContable, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='+', verbose_name='Cuentas por cobrar (clientes)',
    )
    cuenta_proveedores = models.ForeignKey(
        CuentaContable, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='+', verbose_name='Cuentas por pagar (proveedores)',
    )
    cuenta_ingresos_ventas = models.ForeignKey(
        CuentaContable, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='+', verbose_name='Ingresos por ventas',
    )
    cuenta_costo_ventas = models.ForeignKey(
        CuentaContable, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='+', verbose_name='Costo de ventas',
    )
    cuenta_iva_generado = models.ForeignKey(
        CuentaContable, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='+', verbose_name='IVA generado (por pagar)',
    )
    cuenta_iva_descontable = models.ForeignKey(
        CuentaContable, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='+', verbose_name='IVA descontable (crédito fiscal)',
    )
    cuenta_retencion_fuente = models.ForeignKey(
        CuentaContable, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='+', verbose_name='Retención en la fuente por pagar',
    )
    cuenta_inventario_compras = models.ForeignKey(
        CuentaContable, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='+', verbose_name='Inventario en compras',
    )
    cuenta_servicios_compras = models.ForeignKey(
        CuentaContable, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='+', verbose_name='Servicios en compras',
    )
    cuenta_activos_compras = models.ForeignKey(
        CuentaContable, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='+', verbose_name='Activos fijos en compras',
    )
    # Comportamiento
    exigir_periodo_abierto = models.BooleanField(
        'Exigir período abierto para asientos', default=True,
    )
    permitir_asientos_futuros = models.BooleanField(
        'Permitir asientos en fechas futuras', default=False,
    )
    numeracion_asientos_automatica = models.BooleanField(
        'Numeración automática de asientos', default=True,
    )
    numeracion_comprobantes = models.JSONField(default=dict, blank=True)
    inicio_integraciones = models.DateField(null=True, blank=True)
    cuentas_integraciones = models.JSONField(default=dict, blank=True)
    prefijo_asiento = models.CharField(
        'Prefijo de asientos', max_length=10, default='AS',
    )
    siguiente_numero_asiento = models.PositiveIntegerField(
        'Siguiente número de asiento', default=1,
    )
    notas = models.TextField('Notas internas', blank=True)
    actualizado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        null=True, blank=True, related_name='+',
    )
    fecha_actualizacion = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Configuración contable'
        verbose_name_plural = 'Configuraciones contables'

    def __str__(self):
        return f'Config. contable · {self.empresa}'


# ---------------------------------------------------------------------------
# Impuestos
# ---------------------------------------------------------------------------

class ImpuestoContable(models.Model):
    """Impuesto o retención configurable de la empresa."""

    empresa = models.ForeignKey(
        'tenants.Empresa', on_delete=models.CASCADE, related_name='impuestos_contables',
    )
    tipo = models.CharField('Tipo', max_length=15, choices=TipoImpuesto.choices)
    codigo = models.CharField('Código', max_length=20)
    nombre = models.CharField('Nombre', max_length=120)
    tarifa = models.DecimalField(
        'Tarifa (%)', max_digits=7, decimal_places=3, default=Decimal('0'),
    )
    cuenta_contable = models.ForeignKey(
        CuentaContable, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='impuestos', verbose_name='Cuenta contable asociada',
    )
    base_minima = models.DecimalField(
        'Base mínima', max_digits=14, decimal_places=2, default=Decimal('0'),
        help_text='Base gravable mínima a partir de la cual aplica (UVT o valor).',
    )
    activo = models.BooleanField('Activo', default=True)
    es_sistema = models.BooleanField('De sistema', default=False)
    orden = models.PositiveSmallIntegerField(default=0)
    fecha_creacion = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = 'Impuesto contable'
        verbose_name_plural = 'Impuestos contables'
        ordering = ['tipo', 'orden', 'nombre']
        constraints = [
            models.UniqueConstraint(
                fields=['empresa', 'codigo'],
                name='unico_impuesto_codigo_por_empresa',
            ),
        ]

    def __str__(self):
        return f'{self.nombre} ({self.tarifa}%)'



# ---------------------------------------------------------------------------
# Asientos contables (partida doble)
# ---------------------------------------------------------------------------

class TipoAsiento(models.TextChoices):
    MANUAL = 'manual', 'Manual'
    AUTOMATICO = 'automatico', 'Automático'
    APERTURA = 'apertura', 'Apertura'
    CIERRE = 'cierre', 'Cierre'
    AJUSTE = 'ajuste', 'Ajuste'
    COMPROBANTE = 'comprobante', 'Desde comprobante'


class EstadoAsiento(models.TextChoices):
    BORRADOR = 'borrador', 'Borrador'
    CONTABILIZADO = 'contabilizado', 'Contabilizado'
    ANULADO = 'anulado', 'Anulado'


class OrigenAsiento(models.TextChoices):
    MANUAL = 'manual', 'Manual'
    VENTA = 'venta', 'Venta'
    COMPRA = 'compra', 'Compra'
    GASTO = 'gasto', 'Gasto / egreso'
    INGRESO = 'ingreso', 'Ingreso de cliente'
    TESORERIA = 'tesoreria', 'Tesorería / bancos'
    NOMINA = 'nomina', 'Nómina'
    COMPROBANTE = 'comprobante', 'Comprobante contable'
    OTRO = 'otro', 'Otro'


class AsientoContable(models.Model):
    """Asiento de partida doble. Debe cuadrar: Σ débitos = Σ créditos."""

    empresa = models.ForeignKey(
        'tenants.Empresa', on_delete=models.CASCADE, related_name='asientos_contables',
    )
    periodo = models.ForeignKey(
        PeriodoContable, on_delete=models.PROTECT, related_name='asientos',
        null=True, blank=True,
    )
    numero = models.PositiveIntegerField('Número')
    numero_completo = models.CharField('Número completo', max_length=30, blank=True, db_index=True)
    fecha = models.DateField('Fecha', db_index=True)
    tipo = models.CharField(
        max_length=15, choices=TipoAsiento.choices, default=TipoAsiento.MANUAL,
    )
    estado = models.CharField(
        max_length=15, choices=EstadoAsiento.choices, default=EstadoAsiento.BORRADOR, db_index=True,
    )
    concepto = models.CharField('Concepto', max_length=255)
    referencia = models.CharField('Referencia', max_length=80, blank=True)
    origen = models.CharField(
        max_length=15, choices=OrigenAsiento.choices, default=OrigenAsiento.MANUAL, db_index=True,
    )
    origen_modelo = models.CharField(max_length=80, blank=True, db_index=True)
    origen_id = models.PositiveIntegerField(null=True, blank=True, db_index=True)
    total_debito = models.DecimalField(max_digits=16, decimal_places=2, default=Decimal('0'))
    total_credito = models.DecimalField(max_digits=16, decimal_places=2, default=Decimal('0'))
    creado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='+',
    )
    contabilizado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='+',
    )
    fecha_contabilizacion = models.DateTimeField(null=True, blank=True)
    anulado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='+',
    )
    fecha_anulacion = models.DateTimeField(null=True, blank=True)
    motivo_anulacion = models.CharField(max_length=255, blank=True)
    asiento_reverso = models.ForeignKey(
        'self', on_delete=models.SET_NULL, null=True, blank=True, related_name='reversa_de',
    )
    fecha_creacion = models.DateTimeField(auto_now_add=True)
    fecha_actualizacion = models.DateTimeField(auto_now=True)
    historial = AuditedHistoricalRecords()

    class Meta:
        verbose_name = 'Asiento contable'
        verbose_name_plural = 'Asientos contables'
        ordering = ['-fecha', '-numero']
        constraints = [
            models.UniqueConstraint(
                fields=['empresa', 'numero'], name='unico_asiento_numero_por_empresa',
            ),
            models.UniqueConstraint(
                fields=['empresa', 'origen', 'origen_modelo', 'origen_id'],
                condition=Q(origen_id__isnull=False) & ~Q(estado='anulado'),
                name='unico_asiento_origen_activo',
            ),
        ]
        indexes = [
            models.Index(fields=['empresa', 'fecha']),
            models.Index(fields=['empresa', 'estado']),
        ]

    def __str__(self):
        return f'{self.numero_completo or self.numero} · {self.concepto[:40]}'

    @property
    def esta_cuadrado(self):
        return self.total_debito == self.total_credito and self.total_debito > 0


class LineaAsiento(models.Model):
    asiento = models.ForeignKey(
        AsientoContable, on_delete=models.CASCADE, related_name='lineas',
    )
    cuenta = models.ForeignKey(
        CuentaContable, on_delete=models.PROTECT, related_name='lineas_asiento',
    )
    debito = models.DecimalField(max_digits=16, decimal_places=2, default=Decimal('0'))
    credito = models.DecimalField(max_digits=16, decimal_places=2, default=Decimal('0'))
    descripcion = models.CharField(max_length=255, blank=True)
    orden = models.PositiveSmallIntegerField(default=0)

    class Meta:
        verbose_name = 'Línea de asiento'
        verbose_name_plural = 'Líneas de asiento'
        ordering = ['orden', 'id']

    def __str__(self):
        return f'{self.cuenta.codigo} D:{self.debito} C:{self.credito}'

    def clean(self):
        if self.debito < 0 or self.credito < 0:
            raise ValidationError('Débito y crédito no pueden ser negativos.')
        if self.debito > 0 and self.credito > 0:
            raise ValidationError('Una línea no puede tener débito y crédito a la vez.')
        if self.debito == 0 and self.credito == 0:
            raise ValidationError('La línea debe tener débito o crédito.')


# ---------------------------------------------------------------------------
# Comprobantes contables
# ---------------------------------------------------------------------------

class TipoComprobante(models.TextChoices):
    INGRESO = 'ingreso', 'Comprobante de ingreso'
    EGRESO = 'egreso', 'Comprobante de egreso'
    DIARIO = 'diario', 'Comprobante de diario'
    NOTA = 'nota', 'Nota contable'


class EstadoComprobante(models.TextChoices):
    BORRADOR = 'borrador', 'Borrador'
    CONTABILIZADO = 'contabilizado', 'Contabilizado'
    ANULADO = 'anulado', 'Anulado'


class ComprobanteContable(models.Model):
    """Documento de soporte que genera (o se vincula a) un asiento."""

    empresa = models.ForeignKey(
        'tenants.Empresa', on_delete=models.CASCADE, related_name='comprobantes_contables',
    )
    tipo = models.CharField(max_length=12, choices=TipoComprobante.choices, db_index=True)
    numero = models.PositiveIntegerField('Número')
    numero_completo = models.CharField(max_length=30, blank=True, db_index=True)
    fecha = models.DateField(db_index=True)
    concepto = models.CharField(max_length=255)
    tercero_nombre = models.CharField('Tercero', max_length=200, blank=True)
    tercero_documento = models.CharField('NIT / documento', max_length=40, blank=True)
    valor = models.DecimalField(max_digits=16, decimal_places=2, default=Decimal('0'))
    estado = models.CharField(
        max_length=15, choices=EstadoComprobante.choices,
        default=EstadoComprobante.BORRADOR, db_index=True,
    )
    asiento = models.OneToOneField(
        AsientoContable, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='comprobante',
    )
    creado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='+',
    )
    fecha_creacion = models.DateTimeField(auto_now_add=True)
    observaciones = models.TextField(blank=True)

    class Meta:
        verbose_name = 'Comprobante contable'
        verbose_name_plural = 'Comprobantes contables'
        ordering = ['-fecha', '-numero']
        constraints = [
            models.UniqueConstraint(
                fields=['empresa', 'tipo', 'numero'],
                name='unico_comprobante_tipo_numero_empresa',
            ),
        ]

    def __str__(self):
        return f'{self.numero_completo or self.numero} · {self.get_tipo_display()}'


class LineaComprobante(models.Model):
    comprobante = models.ForeignKey(
        ComprobanteContable, on_delete=models.CASCADE, related_name='lineas',
    )
    cuenta = models.ForeignKey(CuentaContable, on_delete=models.PROTECT, related_name='+')
    debito = models.DecimalField(max_digits=16, decimal_places=2, default=Decimal('0'))
    credito = models.DecimalField(max_digits=16, decimal_places=2, default=Decimal('0'))
    descripcion = models.CharField(max_length=255, blank=True)
    orden = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ['orden', 'id']


# ---------------------------------------------------------------------------
# Conciliación bancaria
# ---------------------------------------------------------------------------

class EstadoExtracto(models.TextChoices):
    BORRADOR = 'borrador', 'Borrador'
    EN_PROCESO = 'en_proceso', 'En conciliación'
    CONCILIADO = 'conciliado', 'Conciliado'
    ANULADO = 'anulado', 'Anulado'


class ExtractoBancario(models.Model):
    """Extracto bancario de un método de pago (cuenta de tesorería)."""

    empresa = models.ForeignKey(
        'tenants.Empresa', on_delete=models.CASCADE, related_name='extractos_bancarios',
    )
    metodo_pago = models.ForeignKey(
        'company.PaymentMethod', on_delete=models.PROTECT, related_name='extractos',
    )
    fecha_inicio = models.DateField()
    fecha_fin = models.DateField()
    saldo_inicial = models.DecimalField(max_digits=16, decimal_places=2, default=Decimal('0'))
    saldo_final = models.DecimalField(max_digits=16, decimal_places=2, default=Decimal('0'))
    estado = models.CharField(
        max_length=12, choices=EstadoExtracto.choices, default=EstadoExtracto.BORRADOR, db_index=True,
    )
    notas = models.TextField(blank=True)
    creado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='+',
    )
    conciliado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='+',
    )
    fecha_conciliacion = models.DateTimeField(null=True, blank=True)
    fecha_creacion = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = 'Extracto bancario'
        verbose_name_plural = 'Extractos bancarios'
        ordering = ['-fecha_fin', '-id']

    def __str__(self):
        return f'Extracto {self.metodo_pago.nombre} {self.fecha_inicio}–{self.fecha_fin}'


class LineaExtracto(models.Model):
    extracto = models.ForeignKey(
        ExtractoBancario, on_delete=models.CASCADE, related_name='lineas',
    )
    fecha = models.DateField(db_index=True)
    referencia = models.CharField(max_length=80, blank=True)
    descripcion = models.CharField(max_length=255)
    # Valor positivo = crédito en banco (ingreso); negativo = débito (egreso)
    valor = models.DecimalField(max_digits=16, decimal_places=2)
    conciliado = models.BooleanField(default=False, db_index=True)
    linea_asiento = models.ForeignKey(
        LineaAsiento, on_delete=models.SET_NULL, null=True, blank=True, related_name='conciliaciones',
    )
    movimiento_tesoreria = models.ForeignKey(
        'company.MovimientoMetodoPago', on_delete=models.SET_NULL,
        null=True, blank=True, related_name='conciliaciones_extracto',
    )
    fecha_conciliacion = models.DateTimeField(null=True, blank=True)
    orden = models.PositiveIntegerField(default=0)

    class Meta:
        verbose_name = 'Línea de extracto'
        verbose_name_plural = 'Líneas de extracto'
        ordering = ['fecha', 'orden', 'id']

    def __str__(self):
        return f'{self.fecha} {self.descripcion[:40]} {self.valor}'



class IntegracionContable(models.Model):
    empresa = models.ForeignKey('tenants.Empresa', on_delete=models.CASCADE, related_name='integraciones_contables')
    fuente = models.CharField(max_length=80)
    origen_id = models.PositiveBigIntegerField()
    reversa = models.BooleanField(default=False)
    asiento = models.OneToOneField(
        AsientoContable, on_delete=models.PROTECT, null=True, blank=True, related_name='integracion_operativa',
    )
    procesada = models.BooleanField(default=False)
    error = models.TextField(blank=True)
    creada = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['id']
        constraints = [models.UniqueConstraint(
            fields=('empresa', 'fuente', 'origen_id', 'reversa'), name='unica_integracion_fuente',
        )]
        indexes = [models.Index(fields=('empresa', 'procesada', 'id'))]


from .modelos_perfil import PerfilContableInventario  # noqa: E402,F401

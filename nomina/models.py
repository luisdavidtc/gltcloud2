"""Modelos del módulo de Nómina Electrónica.

Principios:
* Todo egreso de dinero relacionado con un empleado pasa por `ingresos_egresos.Gasto`
  (o se vincula a uno existente). Así no se duplican movimientos de caja/tesorería.
* Los anticipos y liquidaciones quedan registrados en el historial del empleado.
* Campos DIAN (cune, xml, estado_dian, etc.) se preparan para transmisión futura
  sin implementar ni simular envíos a la DIAN.
"""

from decimal import Decimal

from django.conf import settings
from django.db import models
from django.db.models import Q

from core.history import AuditedHistoricalRecords


class TipoDocumento(models.TextChoices):
    CC = 'CC', 'Cédula de ciudadanía'
    CE = 'CE', 'Cédula de extranjería'
    TI = 'TI', 'Tarjeta de identidad'
    PA = 'PA', 'Pasaporte'
    NIT = 'NIT', 'NIT'
    OTRO = 'OTRO', 'Otro'


class EstadoEmpleado(models.TextChoices):
    ACTIVO = 'activo', 'Activo'
    INACTIVO = 'inactivo', 'Inactivo'
    RETIRADO = 'retirado', 'Retirado'


class TipoContrato(models.TextChoices):
    INDEFINIDO = 'indefinido', 'Término indefinido'
    FIJO = 'fijo', 'Término fijo'
    OBRA = 'obra', 'Obra o labor'
    PRESTACION = 'prestacion', 'Prestación de servicios'
    APRENDIZAJE = 'aprendizaje', 'Contrato de aprendizaje'


class TipoConcepto(models.TextChoices):
    DEVENGADO = 'devengado', 'Devengado'
    DEDUCCION = 'deduccion', 'Deducción'


class TipoAnticipo(models.TextChoices):
    ANTICIPO = 'anticipo', 'Anticipo de nómina'
    ADELANTO = 'adelanto', 'Adelanto de nómina'
    OTRO = 'otro', 'Otro pago a empleado'


class EstadoAnticipo(models.TextChoices):
    PENDIENTE = 'pendiente', 'Pendiente de descontar'
    DESCONTADO = 'descontado', 'Descontado en liquidación'
    ANULADO = 'anulado', 'Anulado'


class TipoPeriodo(models.TextChoices):
    MENSUAL = 'mensual', 'Mensual'
    QUINCENAL = 'quincenal', 'Quincenal'
    SEMANAL = 'semanal', 'Semanal'


class EstadoPeriodo(models.TextChoices):
    ABIERTO = 'abierto', 'Abierto'
    CERRADO = 'cerrado', 'Cerrado'
    LIQUIDADO = 'liquidado', 'Liquidado'


class EstadoLiquidacion(models.TextChoices):
    BORRADOR = 'borrador', 'Borrador'
    CALCULADA = 'calculada', 'Calculada'
    PAGADA = 'pagada', 'Pagada'
    ANULADA = 'anulada', 'Anulada'


class EstadoDian(models.TextChoices):
    NO_ENVIADO = 'no_enviado', 'No enviado'
    PENDIENTE = 'pendiente', 'Pendiente de envío'
    ENVIADO = 'enviado', 'Enviado'
    ACEPTADO = 'aceptado', 'Aceptado por DIAN'
    RECHAZADO = 'rechazado', 'Rechazado por DIAN'


# ---------------------------------------------------------------------------
# Empleado y contrato
# ---------------------------------------------------------------------------

class Empleado(models.Model):
    empresa = models.ForeignKey(
        'tenants.Empresa', on_delete=models.CASCADE, related_name='empleados',
    )
    tipo_documento = models.CharField(
        'Tipo de documento', max_length=10, choices=TipoDocumento.choices, default=TipoDocumento.CC,
    )
    documento = models.CharField('Número de documento', max_length=30, db_index=True)
    nombres = models.CharField('Nombres', max_length=120)
    apellidos = models.CharField('Apellidos', max_length=120)
    email = models.EmailField('Correo electrónico', blank=True)
    telefono = models.CharField('Teléfono', max_length=30, blank=True)
    direccion = models.CharField('Dirección', max_length=255, blank=True)
    ciudad = models.CharField('Ciudad', max_length=100, blank=True)
    fecha_nacimiento = models.DateField('Fecha de nacimiento', null=True, blank=True)
    cargo = models.CharField('Cargo', max_length=120, blank=True)
    centro_costo = models.CharField('Centro de costo', max_length=80, blank=True)
    cuenta_bancaria = models.CharField('Cuenta bancaria', max_length=40, blank=True)
    banco = models.CharField('Banco', max_length=80, blank=True)
    tipo_cuenta = models.CharField(
        'Tipo de cuenta', max_length=20, blank=True,
        choices=[('ahorros', 'Ahorros'), ('corriente', 'Corriente')],
    )
    estado = models.CharField(
        'Estado', max_length=12, choices=EstadoEmpleado.choices,
        default=EstadoEmpleado.ACTIVO, db_index=True,
    )
    fecha_ingreso = models.DateField('Fecha de ingreso', null=True, blank=True)
    fecha_retiro = models.DateField('Fecha de retiro', null=True, blank=True)
    observaciones = models.TextField('Observaciones', blank=True)
    creado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name='+',
    )
    fecha_creacion = models.DateTimeField(auto_now_add=True)
    fecha_actualizacion = models.DateTimeField(auto_now=True)
    historial = AuditedHistoricalRecords()

    class Meta:
        verbose_name = 'Empleado'
        verbose_name_plural = 'Empleados'
        ordering = ['apellidos', 'nombres']
        constraints = [
            models.UniqueConstraint(
                fields=['empresa', 'documento'],
                name='unico_empleado_documento_por_empresa',
            ),
        ]

    def __str__(self):
        return f'{self.nombres} {self.apellidos} ({self.documento})'

    @property
    def nombre_completo(self):
        return f'{self.nombres} {self.apellidos}'.strip()

    @property
    def activo(self):
        return self.estado == EstadoEmpleado.ACTIVO

    def contrato_vigente(self):
        return self.contratos.filter(activo=True).order_by('-fecha_inicio').first()


class Contrato(models.Model):
    empleado = models.ForeignKey(Empleado, on_delete=models.CASCADE, related_name='contratos')
    tipo = models.CharField('Tipo de contrato', max_length=20, choices=TipoContrato.choices)
    salario_base = models.DecimalField('Salario base', max_digits=14, decimal_places=2)
    auxilio_transporte = models.DecimalField(
        'Auxilio de transporte', max_digits=14, decimal_places=2, default=Decimal('0'),
    )
    fecha_inicio = models.DateField('Fecha de inicio')
    fecha_fin = models.DateField('Fecha de fin', null=True, blank=True)
    activo = models.BooleanField('Activo', default=True, db_index=True)
    # Seguridad social
    eps = models.CharField('EPS', max_length=100, blank=True)
    fondo_pension = models.CharField('Fondo de pensión', max_length=100, blank=True)
    caja_compensacion = models.CharField('Caja de compensación', max_length=100, blank=True)
    arl = models.CharField('ARL', max_length=100, blank=True)
    nivel_riesgo = models.CharField(
        'Nivel de riesgo ARL', max_length=5, blank=True,
        choices=[('I', 'I'), ('II', 'II'), ('III', 'III'), ('IV', 'IV'), ('V', 'V')],
    )
    # Retención y aportes
    porcentaje_salud_empleado = models.DecimalField(
        '% Salud empleado', max_digits=5, decimal_places=2, default=Decimal('4.00'),
    )
    porcentaje_pension_empleado = models.DecimalField(
        '% Pensión empleado', max_digits=5, decimal_places=2, default=Decimal('4.00'),
    )
    observaciones = models.TextField(blank=True)
    creado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name='+',
    )
    fecha_creacion = models.DateTimeField(auto_now_add=True)
    historial = AuditedHistoricalRecords()

    class Meta:
        verbose_name = 'Contrato'
        verbose_name_plural = 'Contratos'
        ordering = ['-fecha_inicio']

    def __str__(self):
        return f'{self.empleado} · {self.get_tipo_display()} · ${self.salario_base:,.0f}'


# ---------------------------------------------------------------------------
# Conceptos y novedades
# ---------------------------------------------------------------------------

class ConceptoNomina(models.Model):
    """Catálogo de conceptos de nómina por empresa (devengados y deducciones)."""

    empresa = models.ForeignKey(
        'tenants.Empresa', on_delete=models.CASCADE, related_name='conceptos_nomina',
    )
    codigo = models.CharField('Código', max_length=20)
    nombre = models.CharField('Nombre', max_length=120)
    tipo = models.CharField('Tipo', max_length=12, choices=TipoConcepto.choices)
    es_sistema = models.BooleanField(
        'Concepto de sistema', default=False,
        help_text='No se puede eliminar; usado internamente (salario, salud, pensión…).',
    )
    activo = models.BooleanField(default=True)
    orden = models.PositiveSmallIntegerField(default=0)

    class Meta:
        verbose_name = 'Concepto de nómina'
        verbose_name_plural = 'Conceptos de nómina'
        ordering = ['tipo', 'orden', 'nombre']
        constraints = [
            models.UniqueConstraint(
                fields=['empresa', 'codigo'], name='unico_concepto_codigo_por_empresa',
            ),
        ]

    def __str__(self):
        return f'{self.codigo} · {self.nombre}'


class Novedad(models.Model):
    """Novedad del período: horas extras, bonificaciones, deducciones, incapacidad, etc."""

    empresa = models.ForeignKey('tenants.Empresa', on_delete=models.CASCADE, related_name='+')
    empleado = models.ForeignKey(Empleado, on_delete=models.CASCADE, related_name='novedades')
    concepto = models.ForeignKey(ConceptoNomina, on_delete=models.PROTECT, related_name='novedades')
    periodo = models.ForeignKey(
        'PeriodoNomina', on_delete=models.SET_NULL, null=True, blank=True, related_name='novedades',
    )
    fecha = models.DateField('Fecha', db_index=True)
    cantidad = models.DecimalField(
        'Cantidad (horas/días/unidades)', max_digits=10, decimal_places=2, default=Decimal('1'),
    )
    valor_unitario = models.DecimalField('Valor unitario', max_digits=14, decimal_places=2, default=Decimal('0'))
    valor_total = models.DecimalField('Valor total', max_digits=14, decimal_places=2)
    descripcion = models.CharField('Descripción', max_length=255, blank=True)
    liquidacion = models.ForeignKey(
        'Liquidacion', on_delete=models.SET_NULL, null=True, blank=True, related_name='novedades_aplicadas',
    )
    registrado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name='+',
    )
    fecha_registro = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = 'Novedad de nómina'
        verbose_name_plural = 'Novedades de nómina'
        ordering = ['-fecha', '-id']

    def __str__(self):
        return f'{self.empleado} · {self.concepto.nombre} · ${self.valor_total:,.0f}'


# ---------------------------------------------------------------------------
# Anticipos (vinculados a Gasto)
# ---------------------------------------------------------------------------

class AnticipoNomina(models.Model):
    """Anticipo o adelanto de nómina.

    El dinero se mueve únicamente a través del `Gasto` vinculado. Este registro
    sirve para el historial del empleado y para descontarlo en la liquidación.
    """

    empresa = models.ForeignKey('tenants.Empresa', on_delete=models.CASCADE, related_name='+')
    empleado = models.ForeignKey(Empleado, on_delete=models.PROTECT, related_name='anticipos')
    gasto = models.OneToOneField(
        'ingresos_egresos.Gasto', on_delete=models.PROTECT, related_name='anticipo_nomina',
        null=True, blank=True,
    )
    tipo = models.CharField('Tipo', max_length=15, choices=TipoAnticipo.choices, default=TipoAnticipo.ANTICIPO)
    valor = models.DecimalField('Valor', max_digits=14, decimal_places=2)
    fecha = models.DateField('Fecha', db_index=True)
    descripcion = models.CharField('Descripción', max_length=200, blank=True)
    estado = models.CharField(
        'Estado', max_length=12, choices=EstadoAnticipo.choices,
        default=EstadoAnticipo.PENDIENTE, db_index=True,
    )
    liquidacion = models.ForeignKey(
        'Liquidacion', on_delete=models.SET_NULL, null=True, blank=True, related_name='anticipos_descontados',
    )
    registrado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name='+',
    )
    fecha_registro = models.DateTimeField(auto_now_add=True)
    historial = AuditedHistoricalRecords()

    class Meta:
        verbose_name = 'Anticipo de nómina'
        verbose_name_plural = 'Anticipos de nómina'
        ordering = ['-fecha', '-id']

    def __str__(self):
        return f'{self.empleado} · {self.get_tipo_display()} · ${self.valor:,.0f}'


# ---------------------------------------------------------------------------
# Períodos y liquidaciones
# ---------------------------------------------------------------------------

class PeriodoNomina(models.Model):
    empresa = models.ForeignKey('tenants.Empresa', on_delete=models.CASCADE, related_name='periodos_nomina')
    anio = models.PositiveSmallIntegerField('Año')
    mes = models.PositiveSmallIntegerField('Mes')  # 1-12
    tipo_periodo = models.CharField(
        'Tipo de período', max_length=12, choices=TipoPeriodo.choices, default=TipoPeriodo.MENSUAL,
    )
    numero_periodo = models.PositiveSmallIntegerField(
        'Número de período', default=1,
        help_text='1 o 2 para quincenal; 1-4/5 para semanal.',
    )
    fecha_inicio = models.DateField('Fecha inicio')
    fecha_fin = models.DateField('Fecha fin')
    estado = models.CharField(
        'Estado', max_length=12, choices=EstadoPeriodo.choices,
        default=EstadoPeriodo.ABIERTO, db_index=True,
    )
    cerrado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name='+',
    )
    fecha_cierre = models.DateTimeField(null=True, blank=True)
    observaciones = models.TextField(blank=True)

    class Meta:
        verbose_name = 'Período de nómina'
        verbose_name_plural = 'Períodos de nómina'
        ordering = ['-anio', '-mes', '-numero_periodo']
        constraints = [
            models.UniqueConstraint(
                fields=['empresa', 'anio', 'mes', 'tipo_periodo', 'numero_periodo'],
                name='unico_periodo_nomina',
            ),
        ]

    def __str__(self):
        return f'{self.anio}-{self.mes:02d} · {self.get_tipo_periodo_display()} #{self.numero_periodo}'


class Liquidacion(models.Model):
    empresa = models.ForeignKey('tenants.Empresa', on_delete=models.CASCADE, related_name='+')
    periodo = models.ForeignKey(PeriodoNomina, on_delete=models.PROTECT, related_name='liquidaciones')
    empleado = models.ForeignKey(Empleado, on_delete=models.PROTECT, related_name='liquidaciones')
    contrato = models.ForeignKey(Contrato, on_delete=models.PROTECT, null=True, blank=True, related_name='+')
    # Totales calculados
    total_devengado = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal('0'))
    total_deducciones = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal('0'))
    total_anticipos = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal('0'))
    neto_pagar = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal('0'))
    estado = models.CharField(
        'Estado', max_length=12, choices=EstadoLiquidacion.choices,
        default=EstadoLiquidacion.BORRADOR, db_index=True,
    )
    # Pago (cuando se confirma)
    gasto = models.OneToOneField(
        'ingresos_egresos.Gasto', on_delete=models.PROTECT, null=True, blank=True, related_name='liquidacion_nomina',
    )
    fecha_pago = models.DateField(null=True, blank=True)
    metodo_pago = models.ForeignKey(
        'company.PaymentMethod', on_delete=models.PROTECT, null=True, blank=True, related_name='+',
    )
    # DIAN (preparado, sin transmisión)
    cune = models.CharField('CUNE', max_length=100, blank=True)
    estado_dian = models.CharField(
        'Estado DIAN', max_length=15, choices=EstadoDian.choices, default=EstadoDian.NO_ENVIADO,
    )
    xml_nomina = models.TextField('XML nómina electrónica', blank=True)
    fecha_envio_dian = models.DateTimeField(null=True, blank=True)
    respuesta_dian = models.TextField(blank=True)
    # Auditoría
    calculado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name='+',
    )
    fecha_calculo = models.DateTimeField(null=True, blank=True)
    pagado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name='+',
    )
    observaciones = models.TextField(blank=True)
    fecha_creacion = models.DateTimeField(auto_now_add=True)
    historial = AuditedHistoricalRecords()

    class Meta:
        verbose_name = 'Liquidación de nómina'
        verbose_name_plural = 'Liquidaciones de nómina'
        ordering = ['-periodo__anio', '-periodo__mes', 'empleado__apellidos']
        constraints = [
            models.UniqueConstraint(
                fields=['periodo', 'empleado'],
                condition=~Q(estado=EstadoLiquidacion.ANULADA),
                name='unica_liquidacion_activa_por_empleado_periodo',
            ),
        ]

    def __str__(self):
        return f'{self.empleado} · {self.periodo} · Neto ${self.neto_pagar:,.0f}'


class DetalleLiquidacion(models.Model):
    liquidacion = models.ForeignKey(Liquidacion, on_delete=models.CASCADE, related_name='detalles')
    concepto = models.ForeignKey(ConceptoNomina, on_delete=models.PROTECT, related_name='+')
    tipo = models.CharField(max_length=12, choices=TipoConcepto.choices)
    cantidad = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal('1'))
    valor_unitario = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal('0'))
    valor = models.DecimalField(max_digits=14, decimal_places=2)
    descripcion = models.CharField(max_length=255, blank=True)
    orden = models.PositiveSmallIntegerField(default=0)

    class Meta:
        verbose_name = 'Detalle de liquidación'
        verbose_name_plural = 'Detalles de liquidación'
        ordering = ['orden', 'id']

    def __str__(self):
        return f'{self.concepto.nombre}: ${self.valor:,.0f}'


# ---------------------------------------------------------------------------
# Extensión de Gasto (se aplica vía migración + campo en el modelo de ingresos_egresos)
# Los campos empleado / tipo_gasto_nomina se agregan al modelo Gasto existente.
# ---------------------------------------------------------------------------

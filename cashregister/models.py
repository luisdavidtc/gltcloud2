"""
Modelos de la app cashregister (Caja).

Auditoría de arquitectura multiempresa: `CashSession.empresa` se agregó
con el mismo patrón seguro de 3 pasos (nullable -> backfill -> NOT
NULL); ver cashregister/migrations/0004, 0005, 0006. Como `CashSession`
usa `AuditedHistoricalRecords` (django-simple-history), esas mismas 3
migraciones también actualizan `HistoricalCashSession` — mismo criterio
que se usó para `Proveedor` en la Entrega 2. `CashMovement` no tiene su
propio campo `empresa`: siempre se accede a través de `sesion`
(`CashMovement.sesion.empresa`), hereda el aislamiento de su padre.
"""

from decimal import Decimal

from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models, transaction
from django.db.models import Q
from django.utils import timezone

from core.history import AuditedHistoricalRecords


class CajaConfigurada(models.Model):
    empresa = models.ForeignKey('tenants.Empresa', on_delete=models.PROTECT)
    nombre = models.CharField(max_length=100)
    responsable = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    operadores = models.ManyToManyField(settings.AUTH_USER_MODEL, blank=True, related_name='cajas_autorizadas')
    metodos = models.ManyToManyField('company.PaymentMethod', verbose_name='Métodos de pago')
    activa = models.BooleanField(default=True)
    efectivo_inicial = models.DecimalField(max_digits=12, decimal_places=2, default=0, validators=[MinValueValidator(0)])
    limite_efectivo = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True, validators=[MinValueValidator(0)])
    exigir_base = models.BooleanField('Exigir el efectivo inicial configurado', default=False)
    exigir_denominaciones = models.BooleanField('Exigir denominaciones al cerrar', default=True)
    apertura_desde = models.TimeField('Hora mínima de apertura', null=True, blank=True)
    cierre_a_las = models.TimeField('Hora de cierre automático', null=True, blank=True)
    requiere_pin_eliminacion = models.BooleanField(
        'Requerir clave para eliminar producto del carrito', default=True,
    )
    pin_eliminacion_intentos = models.PositiveSmallIntegerField(default=0, editable=False)
    pin_eliminacion_bloqueado_hasta = models.DateTimeField(null=True, editable=False)
    historial = AuditedHistoricalRecords(
        m2m_fields=['operadores', 'metodos'],
        excluded_fields=['pin_eliminacion_intentos', 'pin_eliminacion_bloqueado_hasta'],
    )

    class Meta:
        ordering = ['nombre']
        constraints = [models.UniqueConstraint(fields=['empresa', 'nombre'], name='caja_nombre_por_sucursal')]

    def __str__(self):
        return self.nombre

    def permite(self, usuario):
        return self.responsable_id == usuario.pk or self.operadores.filter(pk=usuario.pk).exists()


class CashSession(models.Model):
    """Sesión de caja: una jornada de trabajo de un usuario, desde la
    apertura (con un saldo inicial) hasta su cierre.

    El cierre (fecha_cierre, saldo_final) se calcula y asigna en
    `cashregister.services.cerrar_caja`, no aquí: el modelo solo
    define los campos y las consultas de solo lectura que se derivan
    de ellos, siguiendo el mismo criterio que separa `Sale` (modelo)
    de `sales.views` (orquestación) en el resto del proyecto.
    """

    class Estado(models.TextChoices):
        ABIERTA = 'abierta', 'Abierta'
        CERRADA = 'cerrada', 'Cerrada'

    empresa = models.ForeignKey(
        'tenants.Empresa',
        on_delete=models.CASCADE,
        related_name='sesiones_caja',
        verbose_name='Empresa',
    )
    numero = models.CharField('Número de sesión', max_length=20, unique=True, blank=True)
    caja = models.ForeignKey(CajaConfigurada, on_delete=models.PROTECT, null=True, blank=True)
    usuario = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name='sesiones_caja',
        verbose_name='Usuario',
    )
    fecha_apertura = models.DateTimeField('Fecha y hora de apertura', auto_now_add=True)
    saldo_inicial = models.DecimalField('Saldo inicial', max_digits=12, decimal_places=2)
    estado = models.CharField(
        'Estado', max_length=10, choices=Estado.choices, default=Estado.ABIERTA, db_index=True,
    )
    observaciones = models.TextField('Observaciones', blank=True)
    fecha_cierre = models.DateTimeField('Fecha y hora de cierre', null=True, blank=True)
    saldo_final = models.DecimalField(
        'Saldo final', max_digits=12, decimal_places=2, null=True, blank=True,
        help_text='Calculado y asignado al cerrar la caja (ver cashregister.services.cerrar_caja).',
    )

    business_date = models.DateField('Fecha de operación', default=timezone.localdate, db_index=True)
    apertura_denominaciones = models.JSONField('Arqueo de apertura', default=dict, blank=True)
    cierre_denominaciones = models.JSONField('Arqueo de cierre', default=dict, blank=True)
    efectivo_esperado = models.DecimalField('Efectivo esperado', max_digits=12, decimal_places=2, null=True, blank=True)
    efectivo_contado = models.DecimalField('Efectivo contado', max_digits=12, decimal_places=2, null=True, blank=True)
    diferencia = models.DecimalField('Diferencia', max_digits=12, decimal_places=2, null=True, blank=True)
    cierre_automatico = models.BooleanField('Cierre automático', default=False)
    motivo_cierre = models.CharField('Motivo del cierre', max_length=150, blank=True)
    cierre_automatico_detectado_en = models.DateTimeField('Detección del cierre automático', null=True, blank=True)

    pin_eliminacion_intentos = models.PositiveSmallIntegerField(default=0, editable=False)
    pin_eliminacion_bloqueado_hasta = models.DateTimeField(null=True, editable=False)

    # El arqueo, diferencia y motivo se incluyen en cada snapshot auditado.
    historial = AuditedHistoricalRecords(excluded_fields=[
        'pin_eliminacion_intentos', 'pin_eliminacion_bloqueado_hasta',
    ])

    class Meta:
        verbose_name = 'Sesión de caja'
        verbose_name_plural = 'Sesiones de caja'
        ordering = ['-fecha_apertura']
        constraints = [
            models.UniqueConstraint(fields=['caja'], condition=Q(estado='abierta'), name='caja_configurada_sesion_abierta'),
            # Garantiza "un usuario solo puede tener una caja abierta por
            # empresa a la vez" a nivel de base de datos (no solo con un `if` en
            # la vista), evitando condiciones de carrera.
            models.UniqueConstraint(
                fields=['usuario', 'empresa'],
                condition=models.Q(estado='abierta'),
                name='unica_caja_abierta_por_usuario_empresa',
            ),
        ]

    def __str__(self):
        return f'{self.numero} - {self.usuario} ({self.get_estado_display()})'

    def validar_metodo(self, metodo):
        if self.caja_id and (
            metodo.company.empresa_id != self.empresa_id
            or not self.caja.metodos.filter(pk=metodo.pk, activo=True).exists()
        ):
            raise ValueError(f'El método {metodo.nombre} no está habilitado para esta caja.')

    def filtrar_metodos(self, metodos):
        if self.caja_id:
            return metodos.filter(pk__in=self.caja.metodos.values('pk'))
        return metodos

    def save(self, *args, **kwargs):
        if self._state.adding:
            from .daily import (
                MENSAJE_FUERA_DE_HORARIO, autorizar_usuario, caja_en_horario,
                expirar_sesiones, fecha_operacion, hora_cierre, zona_empresa,
            )
            from .denominations import calcular_arqueo
            autorizar_usuario(self.usuario, self.empresa, ('admin', 'vendedor', 'cajero'))
            expirar_sesiones(self.empresa, self.usuario)
            if not caja_en_horario(self.empresa):
                # Pasado el corte diario (23:59) no se abre caja: nacería ya vencida.
                raise ValueError(MENSAJE_FUERA_DE_HORARIO.format(hora=f'{hora_cierre():%H:%M}'))
            cantidades, total = calcular_arqueo(self.apertura_denominaciones)
            self.apertura_denominaciones = cantidades
            self.saldo_inicial = total
            self.business_date = fecha_operacion(self.empresa)
            if self.caja_id:
                caja = self.caja
                if caja.empresa_id != self.empresa_id or not caja.activa or not caja.permite(self.usuario):
                    raise ValueError('La caja no está habilitada para este usuario y sucursal.')
                hora_local = timezone.localtime(timezone.now(), zona_empresa(self.empresa)).time()
                if caja.apertura_desde and hora_local < caja.apertura_desde:
                    raise ValueError(f'Esta caja abre a partir de las {caja.apertura_desde:%H:%M}.')
                if caja.cierre_a_las and hora_local >= caja.cierre_a_las:
                    raise ValueError(f'Ya pasó el horario de cierre de esta caja ({caja.cierre_a_las:%H:%M}).')
                if caja.exigir_base and total != caja.efectivo_inicial:
                    raise ValueError('El conteo de apertura debe coincidir con el efectivo inicial configurado.')
                if caja.limite_efectivo is not None and total > caja.limite_efectivo:
                    raise ValueError('El efectivo de apertura supera el límite de la caja.')
            elif CajaConfigurada.objects.filter(empresa_id=self.empresa_id).exists():
                raise ValueError('Selecciona una caja autorizada desde Arqueos.')
        super().save(*args, **kwargs)
        # Igual que RepairOrder.numero_orden: el número necesita el pk,
        # así que se asigna en un segundo save() solo la primera vez.
        if not self.numero:
            self.numero = f'CAJA-{self.pk:05d}'
            super().save(update_fields=['numero'])

    @property
    def arqueo_pendiente(self):
        """True si la caja se cerró automáticamente y nadie ha contado el
        efectivo físico: el esperado está calculado, el contado sigue vacío
        (nunca se inventa una cantidad)."""
        return (
            self.estado == self.Estado.CERRADA and self.cierre_automatico
            and self.efectivo_contado is None
        )

    def ventas_del_periodo(self):
        """Ventas completadas del vendedor de esta sesión, realizadas
        entre la apertura y el cierre (o hasta ahora, si sigue abierta).

        No existe una FK Venta -> CashSession: las ventas en efectivo ya
        quedan enlazadas a la sesión a través de su CashMovement
        (`CashMovement.venta_relacionada`), pero las ventas con otros
        métodos de pago no generan movimiento (no mueven efectivo), así
        que esta consulta por vendedor + rango de fecha es la única
        forma de incluirlas en el resumen/cierre de caja sin tener que
        alterar el modelo `Sale` ni su arquitectura actual.
        """
        from sales.models import Sale

        fin = self.fecha_cierre or timezone.now()
        return (
            Sale.objects.filter(
                vendedor=self.usuario,
                empresa=self.empresa,
                fecha__gte=self.fecha_apertura,
                fecha__lt=fin,
                estado=Sale.Estado.COMPLETADA,
            )
            .filter(Q(sesion_caja=self) if self.caja_id else Q(sesion_caja=self) | Q(sesion_caja__isnull=True))
            .select_related('cliente')
            .prefetch_related('pagos__metodo_pago')
            .order_by('fecha')
        )


class CashMovement(models.Model):
    """Movimiento de caja (Fase 2): ingreso, egreso, gasto, retiro, etc.

    Siempre pertenece a una `CashSession` (nunca se crea suelto). Se
    valida en la vista que la sesión esté 'abierta' y sea la del
    usuario que lo registra; el modelo no lo obliga a nivel de campo
    para no acoplar reglas de negocio al esquema, pero sí impide
    valores negativos o cero (`MinValueValidator`).

    Integración con Ventas (ver cashregister.services):
    - `origen` distingue movimientos creados a mano de los que se
      generan automáticamente al facturar una venta en efectivo (o una
      reparación facturada, que internamente genera una venta).
    - `venta_relacionada` enlaza el movimiento con la venta que lo
      originó (solo para movimientos con origen='venta'); en el resto
      de movimientos (manuales) siempre es nulo.
    """

    class Tipo(models.TextChoices):
        INGRESO = 'ingreso', 'Ingreso'
        EGRESO = 'egreso', 'Egreso'
        GASTO = 'gasto', 'Gasto'
        RETIRO = 'retiro', 'Retiro'
        CONSIGNACION = 'consignacion', 'Consignación'
        AJUSTE_POSITIVO = 'ajuste_positivo', 'Ajuste positivo'
        AJUSTE_NEGATIVO = 'ajuste_negativo', 'Ajuste negativo'
        OTRO = 'otro', 'Otro'

    # Tipos que SUMAN al saldo actual de la caja.
    TIPOS_QUE_SUMAN = (Tipo.INGRESO, Tipo.CONSIGNACION, Tipo.AJUSTE_POSITIVO)
    # Tipos que RESTAN al saldo actual de la caja ('otro' se trata como
    # egreso por defecto: es el criterio más conservador para el
    # control de caja, según lo definido con el cliente en Fase 2).
    TIPOS_QUE_RESTAN = (Tipo.EGRESO, Tipo.GASTO, Tipo.RETIRO, Tipo.AJUSTE_NEGATIVO, Tipo.OTRO)

    class Origen(models.TextChoices):
        """Quién/qué generó el movimiento. 'venta' se asigna automáticamente
        desde cashregister.services.registrar_venta_en_caja al facturar una
        venta en efectivo (o una reparación facturada); 'compra' se asigna
        igual desde purchases.services al confirmar una compra de contado
        (ver `compra_relacionada` más abajo)."""
        MANUAL = 'manual', 'Manual'
        VENTA = 'venta', 'Venta'
        COMPRA = 'compra', 'Compra'

    sesion = models.ForeignKey(
        CashSession,
        on_delete=models.PROTECT,
        related_name='movimientos',
        verbose_name='Sesión de caja',
    )
    fecha_hora = models.DateTimeField('Fecha y hora', auto_now_add=True)
    usuario = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name='movimientos_caja',
        verbose_name='Usuario',
    )
    tipo = models.CharField('Tipo de movimiento', max_length=20, choices=Tipo.choices, db_index=True)
    concepto = models.CharField('Concepto', max_length=150)
    descripcion = models.TextField('Descripción', blank=True)
    valor = models.DecimalField(
        'Valor', max_digits=12, decimal_places=2,
        validators=[MinValueValidator(Decimal('0.01'), message='El valor debe ser mayor a cero.')],
    )
    observaciones = models.TextField('Observaciones', blank=True)

    # Preparación para integración futura con Ventas (ver docstring).
    origen = models.CharField('Origen', max_length=10, choices=Origen.choices, default=Origen.MANUAL, db_index=True)
    venta_relacionada = models.ForeignKey(
        'sales.Sale',
        on_delete=models.SET_NULL,
        related_name='movimientos_caja',
        verbose_name='Venta relacionada',
        null=True,
        blank=True,
        help_text='Venta que originó este movimiento (solo cuando origen="venta"). Nulo en movimientos manuales.',
    )
    compra_relacionada = models.ForeignKey(
        'purchases.Compra',
        on_delete=models.SET_NULL,
        related_name='movimientos_caja',
        verbose_name='Compra relacionada',
        null=True,
        blank=True,
        help_text='Compra que originó este movimiento (solo cuando origen="compra"). Nulo en movimientos manuales o de venta.',
    )

    # Historial de auditoría (usuario, fecha/hora, IP).
    historial = AuditedHistoricalRecords()

    class Meta:
        verbose_name = 'Movimiento de caja'
        verbose_name_plural = 'Movimientos de caja'
        ordering = ['-fecha_hora']

    def __str__(self):
        return f'{self.get_tipo_display()} - {self.concepto} ({self.valor})'

    def save(self, *args, **kwargs):
        from .daily import validar_sesion_actual
        with transaction.atomic():
            roles = {
                self.Origen.MANUAL: ('admin', 'vendedor', 'cajero'),
                self.Origen.VENTA: ('admin', 'vendedor', 'cajero', 'tecnico'),
                self.Origen.COMPRA: ('admin', 'vendedor', 'compras'),
            }.get(self.origen, ())
            if not roles:
                raise ValueError('Origen de movimiento no permitido.')
            es_cobro_salon = bool(
                self.origen == self.Origen.VENTA and self.venta_relacionada_id
                and self.venta_relacionada.lineas_salon.exists()
            )
            if es_cobro_salon:
                if not self.sesion.caja_id or not self.sesion.caja.permite(self.usuario):
                    raise ValueError('El usuario no está autorizado para cobrar en esta caja.')
                sesion = validar_sesion_actual(
                    self.sesion, self.sesion.usuario, self.sesion.empresa,
                )
            else:
                sesion = validar_sesion_actual(self.sesion, self.usuario, self.sesion.empresa, roles=roles)
            if self.venta_relacionada_id and self.venta_relacionada.empresa_id != sesion.empresa_id:
                raise ValueError('La venta pertenece a otra empresa.')
            if self.compra_relacionada_id and self.compra_relacionada.empresa_id != sesion.empresa_id:
                raise ValueError('La compra pertenece a otra empresa.')
            if self.venta_relacionada_id and self.venta_relacionada.sesion_caja_id != sesion.pk:
                raise ValueError('La venta no corresponde a esta sesión de caja.')
            if self.compra_relacionada_id and self.compra_relacionada.sesion_caja_id != sesion.pk:
                raise ValueError('La compra no corresponde a esta sesión de caja.')
            self.sesion = sesion
            self.full_clean()
            if sesion.caja_id:
                from .services import calcular_resumen_movimientos
                if self.pk:
                    raise ValueError('Registra un movimiento de reversión para corregir la caja.')
                saldo = calcular_resumen_movimientos(sesion)[0]['saldo_actual'] + self.afecta_saldo
                limite = sesion.caja.limite_efectivo
                if saldo < 0 or (limite is not None and self.afecta_saldo > 0 and saldo > limite):
                    raise ValueError('El movimiento deja el efectivo fuera de los límites de la caja.')
            return super().save(*args, **kwargs)

    @property
    def afecta_saldo(self):
        """Valor con signo: positivo si suma al saldo, negativo si resta.
        Útil para sumar directamente con `sum()` sobre una lista de
        movimientos sin repetir la clasificación tipo por tipo."""
        if self.tipo in CashMovement.TIPOS_QUE_RESTAN:
            return -self.valor
        return self.valor


class ArqueoParcial(models.Model):
    sesion = models.ForeignKey(CashSession, on_delete=models.PROTECT, related_name='arqueos_parciales')
    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    fecha = models.DateTimeField(auto_now_add=True)
    cantidades = models.JSONField()
    inicial = models.DecimalField(max_digits=12, decimal_places=2)
    ingresos = models.DecimalField(max_digits=14, decimal_places=2)
    egresos = models.DecimalField(max_digits=14, decimal_places=2)
    esperado = models.DecimalField(max_digits=14, decimal_places=2)
    contado = models.DecimalField(max_digits=12, decimal_places=2)
    observaciones = models.TextField(blank=True)
    pagos_registrados = models.JSONField(default=list, blank=True)

    class Meta:
        ordering = ['-fecha', '-pk']

    @property
    def diferencia(self):
        return self.contado - self.esperado

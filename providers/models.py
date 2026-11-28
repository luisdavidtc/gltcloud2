"""
Modelos de la app providers (Proveedores).

Entrega 2 del plan multiempresa (ver /tenants/ROADMAP.md y
/tenants/ENTREGA_2.md): `Proveedor` ahora pertenece a una `Empresa`
(tenants.Empresa). El campo se agregó en 3 migraciones seguras y
reversibles (nullable -> backfill -> NOT NULL); ver
providers/migrations/0002, 0003 y 0004 — que también actualizan
`HistoricalProveedor` (la tabla de auditoría de django-simple-history),
para que el historial de cambios siga funcionando sin perder registros.
"""

from django.conf import settings
from django.db import models

from core.history import AuditedHistoricalRecords
from core.whatsapp import generar_enlace_whatsapp
from tenants.models import Alcance


class Proveedor(models.Model):
    """Proveedor de la empresa (Módulo 1 de la Fase 1).

    `nit` ya no es único de forma global: la unicidad ahora es por
    empresa (dos empresas distintas pueden tener, cada una, un proveedor
    con el mismo NIT — por ejemplo, si ambas le compran al mismo
    distribuidor nacional), ver `Meta.unique_together`.
    """

    class Estado(models.TextChoices):
        ACTIVO = 'activo', 'Activo'
        INACTIVO = 'inactivo', 'Inactivo'

    empresa = models.ForeignKey(
        'tenants.Empresa',
        on_delete=models.CASCADE,
        related_name='proveedores',
        verbose_name='Empresa creadora',
    )
    alcance = models.CharField(
        'Alcance', max_length=15, choices=Alcance.choices, default=Alcance.PROPIO,
        help_text='A qué empresas está disponible este proveedor (ver ProveedorEmpresa).',
    )

    # --- Datos del proveedor ---
    razon_social = models.CharField('Razón social', max_length=200)
    nombre_comercial = models.CharField('Nombre comercial', max_length=200, blank=True)
    nit = models.CharField(
        'NIT / RUT', max_length=30,
        help_text='Identificación tributaria del proveedor. No se permiten duplicados dentro de la misma empresa.',
    )
    documento = models.CharField(
        'Documento', max_length=30, blank=True,
        help_text='Documento adicional (ej. cédula del proveedor persona natural o del representante).',
    )
    persona_contacto = models.CharField('Persona de contacto', max_length=150, blank=True)
    cargo_contacto = models.CharField('Cargo', max_length=100, blank=True)
    telefono = models.CharField('Teléfono', max_length=30, blank=True)
    celular = models.CharField('Celular', max_length=30, blank=True)
    whatsapp = models.CharField(
        'WhatsApp', max_length=30, blank=True,
        help_text='Si se deja vacío, se usa el celular para generar el enlace de WhatsApp.',
    )
    correo = models.EmailField('Correo', blank=True)
    direccion = models.CharField('Dirección', max_length=255, blank=True)
    ciudad = models.CharField('Ciudad', max_length=100, blank=True)
    departamento = models.CharField('Departamento', max_length=100, blank=True)
    pais = models.CharField('País', max_length=100, blank=True, default='Colombia')
    pagina_web = models.URLField('Página web', blank=True)
    estado = models.CharField(
        'Estado', max_length=10, choices=Estado.choices, default=Estado.ACTIVO, db_index=True,
    )
    observaciones = models.TextField('Observaciones', blank=True)

    # --- Condiciones comerciales (usadas por el módulo de Compras) ---
    condicion_pago_dias = models.PositiveIntegerField(
        'Condición de pago en días (heredado)', default=0,
        help_text=(
            'Campo heredado, previo a la Fase N: las condiciones comerciales son '
            'un dato operativo por empresa (cada sucursal puede negociar plazos '
            'distintos con el mismo proveedor) — se movió a ProveedorEmpresa. Se '
            'conserva sin borrar; el código nuevo debe usar '
            'Proveedor.para_empresa(empresa).condicion_pago_dias.'
        ),
    )
    cupo_credito = models.DecimalField(
        'Cupo de crédito (heredado)', max_digits=14, decimal_places=2, default=0,
        help_text='Campo heredado — ver la nota de condicion_pago_dias. Usar ProveedorEmpresa.',
    )

    # --- Trazabilidad ---
    fecha_creacion = models.DateTimeField('Fecha de creación', auto_now_add=True)
    fecha_actualizacion = models.DateTimeField('Fecha de actualización', auto_now=True)
    creado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='proveedores_creados', verbose_name='Usuario creador',
    )
    modificado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='proveedores_modificados', verbose_name='Usuario modificador',
    )

    # Historial de cambios con IP (ver core/history.py)
    historial = AuditedHistoricalRecords()

    class Meta:
        verbose_name = 'Proveedor'
        verbose_name_plural = 'Proveedores'
        ordering = ['razon_social']
        unique_together = [('empresa', 'nit')]

    def __str__(self):
        return self.nombre_comercial or self.razon_social

    def puede_eliminarse(self):
        """Indica si el proveedor puede eliminarse.

        Sin el módulo de Compras (Fase 2) todavía no existe la relación
        inversa `compras`; por eso hoy siempre es True. En cuanto se
        cree el modelo Compra con `related_name='compras'` apuntando a
        este proveedor, esta función empezará a devolver False para los
        proveedores con compras asociadas, sin necesidad de tocarla.
        """
        return not hasattr(self, 'compras') or not self.compras.exists()

    def enlace_whatsapp(self, mensaje=''):
        """Enlace wa.me usando WhatsApp si está definido, o el celular."""
        numero = self.whatsapp or self.celular
        return generar_enlace_whatsapp(numero, mensaje)

    def para_empresa(self, empresa):
        """Devuelve (creando si hace falta) el `ProveedorEmpresa` de
        este proveedor para `empresa` (Fase N)."""
        obj, _ = self.disponibilidad.get_or_create(empresa=empresa)
        return obj

    def compartir_con(self, empresas):
        """Crea (si no existen) las filas `ProveedorEmpresa` para cada
        empresa en `empresas`."""
        for empresa in empresas:
            ProveedorEmpresa.objects.get_or_create(proveedor=self, empresa=empresa)


class ProveedorEmpresa(models.Model):
    """Disponibilidad + condiciones comerciales de un `Proveedor` por
    empresa (Fase N, ver tenants/PLAN_CATALOGO_MAESTRO_MULTIEMPRESA.md,
    sección 5)."""

    proveedor = models.ForeignKey(Proveedor, on_delete=models.CASCADE, related_name='disponibilidad')
    empresa = models.ForeignKey(
        'tenants.Empresa', on_delete=models.CASCADE, related_name='proveedores_disponibles',
    )
    activo = models.BooleanField('Activo en esta empresa', default=True)
    condicion_pago_dias = models.PositiveIntegerField('Condición de pago (días)', default=0)
    cupo_credito = models.DecimalField('Cupo de crédito', max_digits=14, decimal_places=2, default=0)
    fecha_habilitado = models.DateTimeField('Fecha de habilitación', auto_now_add=True)

    class Meta:
        verbose_name = 'Disponibilidad de proveedor por empresa'
        verbose_name_plural = 'Disponibilidad de proveedores por empresa'
        unique_together = [('proveedor', 'empresa')]

    def __str__(self):
        return f'{self.proveedor} → {self.empresa}'

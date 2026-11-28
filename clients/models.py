"""
Modelos de la app clients.

Entrega 2 del plan multiempresa (ver /tenants/ROADMAP.md y
/tenants/ENTREGA_2.md): `Client` ahora pertenece a una `Empresa`
(tenants.Empresa). El campo se agregó en 3 migraciones seguras y
reversibles (nullable -> backfill -> NOT NULL); ver
clients/migrations/0002, 0003 y 0004.
"""

from decimal import Decimal

from django.db import models

from tenants.models import Alcance


class TipoPersona(models.TextChoices):
    NATURAL = 'natural', 'Persona Natural'
    JURIDICA = 'juridica', 'Persona Jurídica'


class TipoIdentificacion(models.TextChoices):
    """Tipos de identificación oficiales de Colombia (RUES/DIAN)."""
    REGISTRO_CIVIL = 'registro_civil', 'Registro Civil'
    TARJETA_IDENTIDAD = 'tarjeta_identidad', 'Tarjeta de Identidad'
    CEDULA_CIUDADANIA = 'cedula_ciudadania', 'Cédula de Ciudadanía'
    CEDULA_EXTRANJERIA = 'cedula_extranjeria', 'Cédula de Extranjería'
    NIT = 'nit', 'NIT'
    PASAPORTE = 'pasaporte', 'Pasaporte'
    PPT = 'ppt', 'Permiso por Protección Temporal (PPT)'
    DOC_EXTRANJERO = 'doc_extranjero', 'Documento de Identificación Extranjero'


class Client(models.Model):
    """Cliente de la empresa.

    `documento` ya no es único de forma global: la unicidad ahora es por
    empresa (dos empresas distintas pueden tener, cada una, un cliente con
    el mismo número de documento), ver `Meta.unique_together`.

    `nombre` guarda el nombre completo (Persona Natural) o la razón
    social (Persona Jurídica); `apellido` solo aplica a Persona Natural y
    queda vacío en Persona Jurídica (por eso es opcional). Se decidió así
    en vez de agregar un campo `razon_social` aparte para no duplicar
    "el nombre del cliente" en dos campos distintos según el tipo.
    """

    empresa = models.ForeignKey(
        'tenants.Empresa',
        on_delete=models.CASCADE,
        related_name='clientes',
        verbose_name='Empresa creadora',
    )
    alcance = models.CharField(
        'Alcance', max_length=15, choices=Alcance.choices, default=Alcance.PROPIO,
        help_text='A qué empresas está disponible este cliente (ver ClienteEmpresa).',
    )
    tipo_persona = models.CharField(
        'Tipo de persona', max_length=20,
        choices=TipoPersona.choices, default=TipoPersona.NATURAL,
    )
    tipo_identificacion = models.CharField(
        'Tipo de identificación', max_length=20,
        choices=TipoIdentificacion.choices, default=TipoIdentificacion.CEDULA_CIUDADANIA,
    )
    nombre = models.CharField('Nombre o Razón Social', max_length=150)
    apellido = models.CharField(
        'Apellido', max_length=100, blank=True,
        help_text='Solo aplica a Persona Natural; se deja vacío en Persona Jurídica.',
    )
    documento = models.CharField('Documento', max_length=30)
    digito_verificacion = models.CharField(
        'DV', max_length=1, blank=True,
        help_text='Dígito de verificación del NIT (solo aplica a Persona Jurídica con NIT).',
    )
    telefono = models.CharField('Teléfono', max_length=30, blank=True)
    celular = models.CharField('Celular', max_length=30, blank=True)
    email = models.EmailField('Correo electrónico', blank=True)
    ciudad = models.CharField('Ciudad', max_length=100, blank=True)
    departamento = models.CharField('Departamento', max_length=100, blank=True)
    direccion = models.CharField('Dirección', max_length=255, blank=True)
    observaciones = models.TextField('Observaciones', blank=True)
    huella_dactilar_id = models.CharField(
        'ID de huella dactilar',
        max_length=120,
        blank=True,
        help_text=(
            'Reservado para futuras integraciones biométricas (lector de huella). '
            'No se captura todavía desde la interfaz.'
        ),
    )
    fecha_registro = models.DateTimeField('Fecha de registro', auto_now_add=True)

    limite_credito = models.DecimalField(
        'Límite de crédito (heredado)', max_digits=14, decimal_places=2, default=0,
        help_text=(
            'Campo heredado, previo a la Fase N: el cupo de crédito es un dato '
            'operativo por empresa (la empresa que le vende a crédito es la que '
            'decide su propio cupo) — se movió a ClienteEmpresa. Se conserva sin '
            'borrar (regla de migración segura); el código nuevo debe usar '
            'Client.para_empresa(empresa).limite_credito.'
        ),
    )
    saldo_utilizado = models.DecimalField(
        'Saldo utilizado (heredado)', max_digits=14, decimal_places=2, default=0,
        help_text='Campo heredado — ver la nota de limite_credito. Usar ClienteEmpresa.',
    )

    class Meta:
        verbose_name = 'Cliente'
        verbose_name_plural = 'Clientes'
        ordering = ['nombre', 'apellido']
        unique_together = [('empresa', 'documento')]

    def __str__(self):
        return f'{self.nombre_completo} ({self.documento})'

    def save(self, *args, **kwargs):
        campos = kwargs.get('update_fields')
        if campos is None or 'nombre' in campos:
            self.nombre = self.nombre.upper()
        if campos is None or 'apellido' in campos:
            self.apellido = self.apellido.upper()
        super().save(*args, **kwargs)
        # Todo cliente nuevo queda disponible en su empresa propietaria.
        # Sin esta fila, Cotizaciones (que filtra por ClienteEmpresa activa)
        # lo rechaza con "Escoja una opción válida". get_or_create no
        # reactiva una disponibilidad que alguien desactivó a propósito.
        if self.empresa_id:
            ClienteEmpresa.objects.get_or_create(cliente=self, empresa_id=self.empresa_id)

    def para_empresa(self, empresa):
        """Devuelve (creando si hace falta) el `ClienteEmpresa` de este
        cliente para `empresa` (Fase N) — punto único de acceso al
        cupo de crédito y saldo utilizado por empresa."""
        obj, _ = self.disponibilidad.get_or_create(empresa=empresa)
        return obj

    def compartir_con(self, empresas):
        """Crea (si no existen) las filas `ClienteEmpresa` para cada
        empresa en `empresas`. No quita acceso a las que no estén en
        la lista (acción explícita aparte)."""
        for empresa in empresas:
            ClienteEmpresa.objects.get_or_create(cliente=self, empresa=empresa)

    @property
    def nombre_completo(self):
        if self.apellido:
            return f'{self.nombre} {self.apellido}'
        return self.nombre

    @property
    def cupo_disponible(self):
        """Cupo de crédito que le queda por usar al cliente."""
        return (self.limite_credito or Decimal('0')) - (self.saldo_utilizado or Decimal('0'))

    def tiene_cupo(self, valor):
        """True si el cliente puede cubrir `valor` con su cupo disponible."""
        return self.cupo_disponible >= (valor or Decimal('0'))

    def cupo_disponible_en(self, empresa):
        """Igual que `cupo_disponible`, pero con el cupo/saldo reales de
        `empresa` (Fase N, ClienteEmpresa) — usar esta versión en
        código nuevo; `cupo_disponible` queda por compatibilidad."""
        ce = self.para_empresa(empresa)
        return (ce.limite_credito or Decimal('0')) - (ce.saldo_utilizado or Decimal('0'))

    def tiene_cupo_en(self, empresa, valor):
        return self.cupo_disponible_en(empresa) >= (valor or Decimal('0'))


class ClienteEmpresa(models.Model):
    """Disponibilidad + datos operativos de un `Client` por empresa
    (Fase N, ver tenants/PLAN_CATALOGO_MAESTRO_MULTIEMPRESA.md, sección
    5): el cliente maestro (nombre/documento/contacto) es el mismo para
    todas las empresas que lo tengan habilitado, pero el cupo de
    crédito y el saldo utilizado son propios de cada una — las ventas a
    crédito de la Empresa A nunca afectan el cupo que le queda al mismo
    cliente en la Empresa B."""

    cliente = models.ForeignKey(Client, on_delete=models.CASCADE, related_name='disponibilidad')
    empresa = models.ForeignKey(
        'tenants.Empresa', on_delete=models.CASCADE, related_name='clientes_disponibles',
    )
    activo = models.BooleanField('Activo en esta empresa', default=True)
    limite_credito = models.DecimalField('Límite de crédito', max_digits=14, decimal_places=2, default=0)
    saldo_utilizado = models.DecimalField('Saldo utilizado', max_digits=14, decimal_places=2, default=0)
    fecha_habilitado = models.DateTimeField('Fecha de habilitación', auto_now_add=True)

    class Meta:
        verbose_name = 'Disponibilidad de cliente por empresa'
        verbose_name_plural = 'Disponibilidad de clientes por empresa'
        unique_together = [('cliente', 'empresa')]

    def __str__(self):
        return f'{self.cliente} → {self.empresa}'

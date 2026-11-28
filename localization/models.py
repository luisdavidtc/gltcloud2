"""
App `localization` — capa de localización multipaís de GLT Cloud.

## Punto de partida (lo que ya existía, revisado antes de escribir una
sola línea de este archivo, para no duplicar nada — ver el informe de
entrega para el detalle completo):

- `tenants.Empresa.pais` y `tenants.Empresa.moneda` ya existen, pero
  son texto libre (`CharField`), sin ningún catálogo detrás ni ninguna
  consecuencia real en el resto del sistema — es exactamente el "país
  solo visual" que se pidió dejar de tener. No se tocan en esta fase
  (siguen funcionando igual que hoy); se dejan como snapshot heredado,
  igual que se hizo con `CustomUser.empresa` en la Fase 1 de multiempresa.
- `company.Company` (+ sus sub-modelos `InvoiceSettings`, `SalesSettings`,
  etc.) **ya es, en la práctica, la configuración fiscal colombiana**
  por empresa: tiene NIT, régimen tributario, responsable de IVA,
  moneda, resolución DIAN, prefijo y consecutivo de facturación — y
  `Sale.asignar_numero_factura()` (`sales/models.py`) ya consume
  `InvoiceSettings.consecutivo_actual` con bloqueo (`select_for_update`)
  para numerar cada venta. Por eso esta app **no crea un
  `ConfiguracionFiscalColombia` nuevo**: reutiliza `Company` tal cual
  está, sin tocarla, tratándola como el detalle fiscal de Colombia.
- Venezuela no tiene ningún equivalente todavía — `ConfiguracionFiscalVenezuela`
  de este archivo es el primer modelo real para ese país.

## Lo que sí es nuevo aquí

- `Moneda`: catálogo formal (código ISO 4217 + símbolo + nombre) — el
  "representación formal" que pide el punto 7 del pedido, para dejar
  de asumir "$" = COP en cualquier parte del código.
- `Pais`: catálogo de países soportados (por ahora Colombia y
  Venezuela), cada uno con su moneda por defecto.
- `EmpresaPais`: la relación explícita Empresa + País (punto 3 del
  pedido) — sin ella no hay forma de saber si una empresa ya tiene
  configuración fiscal para un país sin adivinarlo. Es lo que hace que
  "cambiar de país" sea real y no solo un valor de sesión suelto.
- `ConfiguracionFiscalVenezuela`: el detalle fiscal venezolano
  (RIF, ISLR, providencia, prefijo/consecutivo propios), en su propio
  modelo — nunca reutilizando ni deformando los campos de `Company`,
  que son explícitamente colombianos (`resolucion_dian`, régimen
  tributario DIAN, etc.).

## Cómo se evita el "if pais == 'CO': ... elif pais == 'VE': ..." repetido

Ver `localization/services.py`: es el único lugar del proyecto que
sabe "para Colombia la configuración fiscal vive en `company.Company`,
para Venezuela vive en `ConfiguracionFiscalVenezuela`". Cualquier vista
o servicio de otra app que necesite la configuración fiscal de la
empresa activa llama a esas funciones, sin repetir la distinción por
país en ningún otro archivo (tal como pide el punto 18 del pedido:
"cuando un if sea inevitable, centralízalo dentro de la capa de
localización").

## Alcance de esta entrega (Fase 1 del multipaís)

Esta app agrega únicamente el catálogo y las relaciones — ningún
modelo existente se modifica, no hay middleware, vista, formulario,
template ni URL nueva todavía. Eso es la Fase 2 (selector de país en
el login, `request.pais_actual`, páginas `/configuracion/fiscal/...`),
pendiente de tu validación de esta fase primero — ver el informe de
entrega para el detalle completo de por qué se dividió así.
"""

from django.conf import settings
from django.db import models


class Moneda(models.Model):
    """Catálogo formal de monedas (punto 7 del pedido): código ISO 4217,
    símbolo y nombre, en vez de asumir "$" = COP en cualquier parte del
    código."""

    codigo = models.CharField(
        'Código ISO 4217', max_length=3, unique=True,
        help_text='Ej. COP, VES, USD.',
    )
    nombre = models.CharField('Nombre', max_length=60)
    simbolo = models.CharField('Símbolo', max_length=5)
    activa = models.BooleanField('Activa', default=True)

    class Meta:
        verbose_name = 'Moneda'
        verbose_name_plural = 'Monedas'
        ordering = ['codigo']

    def __str__(self):
        return f'{self.codigo} — {self.nombre}'


class Pais(models.Model):
    """Catálogo de países soportados por la localización. Agregar un
    país nuevo (punto 18 del pedido, "Ecuador, Panamá, Perú, México...")
    es, en esta capa, una fila nueva aquí — no una rama de código nueva
    en el resto del sistema."""

    codigo = models.CharField(
        'Código ISO 3166-1 alfa-2', max_length=2, unique=True,
        help_text='Ej. CO, VE.',
    )
    nombre = models.CharField('Nombre', max_length=60)
    bandera_emoji = models.CharField(
        'Bandera (emoji)', max_length=8, blank=True,
        help_text='Ej. 🇨🇴 — se usa tal cual en el selector de país del login.',
    )
    moneda_predeterminada = models.ForeignKey(
        Moneda, on_delete=models.PROTECT, related_name='paises_default',
        verbose_name='Moneda predeterminada',
        help_text='La moneda con la que arranca la configuración fiscal de '
                   'una empresa nueva en este país (Colombia → COP, '
                   'Venezuela → VES). No impide operar en otra moneda '
                   '(ver EmpresaPais.moneda_operativa).',
    )
    identificador_fiscal_nombre = models.CharField(
        'Nombre del identificador fiscal', max_length=20,
        help_text='Cómo se llama el identificador fiscal de empresa en este '
                   'país, para usarlo en textos de formularios/facturas sin '
                   'codificarlo a mano en cada template. Ej. "NIT", "RIF".',
    )
    activo = models.BooleanField(
        'Activo', default=True,
        help_text='Si está desmarcado, no aparece como opción en el selector '
                   'de país del login (Fase 2), aunque las empresas que ya '
                   'lo tengan configurado conservan sus datos.',
    )
    orden = models.PositiveSmallIntegerField(
        'Orden', default=0,
        help_text='Orden de aparición en el selector de país (Fase 2).',
    )

    class Meta:
        verbose_name = 'País'
        verbose_name_plural = 'Países'
        ordering = ['orden', 'nombre']

    def __str__(self):
        return f'{self.bandera_emoji} {self.nombre}'.strip()


class EmpresaPais(models.Model):
    """La relación explícita Empresa + País que pide el punto 3 del
    pedido: "la configuración fiscal NO debe ser global, debe estar
    relacionada como mínimo con EMPRESA + PAÍS".

    Existir esta fila para (empresa, país) es lo que dice "esta empresa
    opera en este país"; el detalle fiscal específico de cada país vive
    aparte (`company.Company` para Colombia, `ConfiguracionFiscalVenezuela`
    para Venezuela — ver `localization/services.py`), nunca en esta
    tabla, para que agregar un país nuevo nunca implique agregarle
    columnas a este modelo.

    Preparado para multisucursal (punto 14 del pedido): como cada
    sucursal ya es su propia `Empresa` (Fase 1 del rediseño
    multiempresa, `tenants.Empresa.empresa_principal`), una sucursal
    puede tener su propia fila `EmpresaPais` — y por lo tanto su propia
    `Company`/`ConfiguracionFiscalVenezuela` — distinta a la de su
    empresa principal, sin que este modelo tenga que saber nada de
    jerarquías: hereda esa capacidad automáticamente por apoyarse en
    `Empresa`, no en un supuesto "una sola configuración por grupo".
    """

    empresa = models.ForeignKey(
        'tenants.Empresa', on_delete=models.CASCADE,
        related_name='paises_habilitados', verbose_name='Empresa',
    )
    pais = models.ForeignKey(
        Pais, on_delete=models.PROTECT,
        related_name='empresas', verbose_name='País',
    )
    moneda_operativa = models.ForeignKey(
        Moneda, on_delete=models.PROTECT, related_name='empresas_pais',
        verbose_name='Moneda operativa',
        help_text='Con qué moneda opera esta empresa en este país (por '
                   'defecto, la moneda predeterminada del país — ej. '
                   'Venezuela podría operar en USD en vez de VES, sección '
                   '7 del pedido).',
    )
    es_predeterminado = models.BooleanField(
        'País predeterminado de esta empresa', default=False,
        help_text='El país que se preselecciona en el login para esta '
                   'empresa. Solo uno por empresa (ver Meta.constraints).',
    )
    activo = models.BooleanField(
        'Activo', default=True,
        help_text='El Superadministrador puede activar/desactivar un país '
                   'para una empresa sin borrar su configuración fiscal '
                   '(punto 16 del pedido).',
    )
    fecha_asignacion = models.DateTimeField('Fecha de asignación', auto_now_add=True)
    asignado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='paises_empresa_asignados', verbose_name='Asignado por',
    )

    class Meta:
        verbose_name = 'País habilitado para empresa'
        verbose_name_plural = 'Países habilitados para empresas'
        ordering = ['empresa__nombre_comercial', 'pais__orden']
        constraints = [
            models.UniqueConstraint(
                fields=['empresa', 'pais'], name='un_pais_una_vez_por_empresa',
            ),
            # Mismo patrón que `tenants.Empresa.es_principal`: una
            # empresa no puede tener dos países marcados como
            # "predeterminado" a la vez, exigido en la base de datos.
            models.UniqueConstraint(
                fields=['empresa'], condition=models.Q(es_predeterminado=True),
                name='un_solo_pais_predeterminado_por_empresa',
            ),
        ]

    def __str__(self):
        marca = ' · predeterminado' if self.es_predeterminado else ''
        return f'{self.empresa} — {self.pais}{marca}'


class ConfiguracionFiscalVenezuela(models.Model):
    """Detalle fiscal venezolano por empresa — el equivalente de
    `company.Company` + `company.InvoiceSettings`, pero con los campos
    propios de Venezuela (RIF, ISLR, providencia SENIAT), en vez de
    forzarlos dentro del modelo colombiano existente.

    Deliberadamente **no** afirma ni simula ninguna integración real
    con el SENIAT (punto 6 del pedido, "NO implementes una falsa
    integración con SENIAT"): los campos de esta sección son solo el
    lugar donde guardar los datos el día que se conecte un proveedor
    fiscal autorizado — hoy no ejecutan ninguna llamada externa.
    """

    class RegimenFiscal(models.TextChoices):
        ORDINARIO = 'ordinario', 'Contribuyente ordinario'
        FORMAL = 'formal', 'Contribuyente formal'
        ESPECIAL = 'especial', 'Contribuyente especial'
        NO_RESPONSABLE = 'no_responsable', 'No responsable de IVA'

    empresa_pais = models.OneToOneField(
        EmpresaPais, on_delete=models.CASCADE, related_name='configuracion_venezuela',
        verbose_name='Empresa/País',
        help_text='Debe apuntar a una fila EmpresaPais cuyo país sea Venezuela '
                   '(se valida en el formulario de la Fase 2, no aquí, para no '
                   'acoplar este modelo a la lógica de esa validación).',
    )

    # --- Datos de la empresa ---
    rif = models.CharField('RIF', max_length=20, blank=True)
    razon_social = models.CharField('Razón social', max_length=200, blank=True)
    nombre_comercial = models.CharField('Nombre comercial', max_length=150, blank=True)
    direccion = models.CharField('Dirección', max_length=255, blank=True)
    estado_venezuela = models.CharField(
        'Estado', max_length=100, blank=True,
        help_text='División administrativa venezolana (ej. Miranda, Zulia) — '
                   'se llama "estado_venezuela" para no confundirse con '
                   'Empresa.Estado (prueba/activa/suspendida).',
    )
    municipio = models.CharField('Municipio', max_length=100, blank=True)

    # --- Impuestos ---
    regimen_fiscal = models.CharField(
        'Régimen fiscal', max_length=20, choices=RegimenFiscal.choices, blank=True,
    )
    responsable_iva = models.BooleanField('Responsable de IVA', default=True)
    iva_porcentaje = models.DecimalField(
        'IVA general (%)', max_digits=5, decimal_places=2, default=16,
        help_text='Alícuota general de IVA vigente en Venezuela (configurable '
                   'porque cambia por decreto con más frecuencia que en '
                   'Colombia — no se codifica fijo en ningún cálculo).',
    )
    aplica_islr = models.BooleanField(
        'Aplica retención de ISLR', default=False,
        help_text='Impuesto Sobre la Renta — se activa según el módulo '
                   'contable/fiscal que corresponda (punto 6 del pedido).',
    )
    providencia_fiscal = models.CharField(
        'Providencia / configuración SENIAT', max_length=100, blank=True,
        help_text='Número de providencia administrativa aplicable, si la '
                   'empresa está sujeta a alguna (ej. retenciones de IVA).',
    )

    # --- Facturación ---
    prefijo_facturacion = models.CharField('Prefijo de facturación', max_length=10, blank=True)
    consecutivo_inicial = models.PositiveIntegerField('Consecutivo inicial', default=1)
    consecutivo_actual = models.PositiveIntegerField('Consecutivo actual', default=1)

    # --- Sistema ---
    fecha_creacion = models.DateTimeField('Fecha de creación', auto_now_add=True)
    fecha_modificacion = models.DateTimeField('Fecha de última modificación', auto_now=True)

    class Meta:
        verbose_name = 'Configuración fiscal — Venezuela'
        verbose_name_plural = 'Configuraciones fiscales — Venezuela'

    def __str__(self):
        return f'Configuración fiscal Venezuela de {self.empresa_pais.empresa}'

    @property
    def configuracion_minima_completa(self):
        """True si ya tiene lo mínimo para poder facturar (RIF y razón
        social). Lo usa `localization.services` para decidir si se debe
        redirigir a "Complete la configuración fiscal de Venezuela"
        (punto 20 del pedido) — la Fase 2 conecta esto a una vista real."""
        return bool(self.rif and self.razon_social)

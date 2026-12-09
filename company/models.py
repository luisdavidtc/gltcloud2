"""
Modelos de la app company (Configuración de Empresa).

Contiene el modelo núcleo `Company` (datos generales, fiscales, regionales
y de sistema) y seis sub-modelos relacionados 1 a 1, cada uno enfocado en
una sección de configuración: Identidad Visual, Facturación, Ventas,
Impresión, WhatsApp y Correo.

Aislamiento multiempresa
------------------------
Hasta la auditoría de seguridad de julio 2026, `Company` se manejaba como
singleton (siempre pk=1, obtenido con `Company.get_solo()`): todas las
empresas del sistema veían y editaban la misma fila de configuración
(nombre comercial, NIT, logo, facturación, impresión, WhatsApp, correo).
Se corrigió agregando `empresa` (OneToOne a `tenants.Empresa`): ahora cada
empresa tiene su propia `Company`, obtenida con `Company.para_empresa(empresa)`
en vez del antiguo singleton. Los sub-modelos (OneToOne a `Company`, no a
`Empresa` directamente) quedan aislados automáticamente al estarlo su
`Company`.

Los campos `estado`, `activo`, `licencia` y `version_erp` ya están
presentes para cuando se active la facturación por suscripción (SaaS),
aunque todavía no se implementa esa lógica.
"""

from django.conf import settings
from django.db import models


class Company(models.Model):
    """Datos generales, fiscales, regionales y de sistema de la empresa.

    Núcleo del módulo de configuración. Una fila por tenant (`empresa`);
    usar `Company.para_empresa(empresa)` para obtener/crear la fila de una
    empresa en vez de instanciar el modelo directamente.
    """

    class TipoEmpresa(models.TextChoices):
        NATURAL = 'natural', 'Persona Natural'
        JURIDICA = 'juridica', 'Persona Jurídica'

    class RegimenTributario(models.TextChoices):
        SIMPLIFICADO = 'simplificado', 'Régimen Simplificado'
        COMUN = 'comun', 'Régimen Común'
        SIMPLE = 'simple', 'Régimen Simple de Tributación'
        NO_RESPONSABLE = 'no_responsable', 'No Responsable de IVA'

    class Moneda(models.TextChoices):
        COP = 'COP', 'Peso Colombiano (COP)'
        USD = 'USD', 'Dólar Estadounidense (USD)'
        EUR = 'EUR', 'Euro (EUR)'
        MXN = 'MXN', 'Peso Mexicano (MXN)'

    class Idioma(models.TextChoices):
        ES = 'es', 'Español'
        EN = 'en', 'Inglés'

    class Estado(models.TextChoices):
        ACTIVA = 'activa', 'Activa'
        SUSPENDIDA = 'suspendida', 'Suspendida'
        PRUEBA = 'prueba', 'En prueba'

    # --- Datos generales ---
    nombre_comercial = models.CharField('Nombre comercial', max_length=150, blank=True)
    razon_social = models.CharField('Razón social', max_length=150, blank=True)
    representante_legal = models.CharField('Representante legal', max_length=150, blank=True)
    nit = models.CharField('NIT', max_length=30, blank=True)
    tipo_empresa = models.CharField(
        'Tipo de empresa', max_length=20,
        choices=TipoEmpresa.choices, blank=True,
    )
    regimen_tributario = models.CharField(
        'Régimen tributario', max_length=20,
        choices=RegimenTributario.choices, blank=True,
    )
    responsable_iva = models.BooleanField('Responsable de IVA', default=True)
    actividad_economica = models.CharField(
        'Actividad económica', max_length=150, blank=True,
        help_text='Código CIIU y/o descripción de la actividad principal.',
    )

    # --- Ubicación ---
    direccion = models.CharField('Dirección', max_length=255, blank=True)
    pais = models.CharField('País', max_length=100, blank=True, default='Colombia')
    departamento = models.CharField('Departamento', max_length=100, blank=True)
    municipio = models.CharField('Municipio / Ciudad', max_length=100, blank=True)
    codigo_postal = models.CharField('Código postal', max_length=20, blank=True)

    # --- Contacto ---
    telefono = models.CharField('Teléfono', max_length=30, blank=True)
    whatsapp = models.CharField('WhatsApp', max_length=30, blank=True)
    correo = models.EmailField('Correo electrónico', blank=True)
    sitio_web = models.URLField('Sitio web', blank=True)

    # --- Regional ---
    moneda = models.CharField('Moneda', max_length=3, choices=Moneda.choices, default=Moneda.COP)
    simbolo_moneda = models.CharField('Símbolo de moneda', max_length=5, default='$')
    idioma = models.CharField('Idioma', max_length=5, choices=Idioma.choices, default=Idioma.ES)
    zona_horaria = models.CharField('Zona horaria', max_length=50, default='America/Bogota')

    # --- Sistema (preparado para SaaS) ---
    fecha_creacion = models.DateTimeField('Fecha de creación', auto_now_add=True)
    fecha_modificacion = models.DateTimeField('Fecha de última modificación', auto_now=True)
    estado = models.CharField('Estado', max_length=20, choices=Estado.choices, default=Estado.ACTIVA)
    activo = models.BooleanField('Activo', default=True)
    licencia = models.CharField('Licencia', max_length=50, blank=True, default='Estándar')
    version_erp = models.CharField('Versión del ERP', max_length=20, blank=True, default='1.0')

    preferencias_notificaciones = models.JSONField(default=dict, blank=True)
    cuentas_contables_activas = models.BooleanField('Activar cuentas contables', default=False)
    asientos_automaticos_activos = models.BooleanField('Activar asientos automáticos', default=False)

    # --- Tenant (aislamiento multiempresa) ---
    empresa = models.OneToOneField(
        'tenants.Empresa', on_delete=models.CASCADE, null=True, blank=True,
        related_name='configuracion', verbose_name='Empresa',
        help_text='Empresa (tenant) a la que pertenece esta configuración.',
    )

    class Meta:
        verbose_name = 'Empresa'
        verbose_name_plural = 'Configuración de Empresa'
        constraints = [models.CheckConstraint(
            condition=models.Q(cuentas_contables_activas=True) | models.Q(asientos_automaticos_activos=False),
            name='company_asientos_requieren_cuentas',
        )]

    def __str__(self):
        return self.nombre_comercial or 'Configuración de la empresa'

    @classmethod
    def para_empresa(cls, empresa):
        """Devuelve la `Company` (configuración operativa) de la empresa
        dada, creándola si todavía no existe. La fila nueva se precarga
        con los datos que ya se conocen en `tenants.Empresa` (nombre,
        NIT, contacto) para que el administrador no tenga que volver a
        escribirlos, aunque a partir de ahí cada modelo se edita por
        separado."""
        company, _ = cls.objects.get_or_create(
            empresa=empresa,
            defaults={
                'nombre_comercial': empresa.nombre_comercial,
                'razon_social': empresa.razon_social,
                'nit': empresa.nit,
                'direccion': empresa.direccion,
                'pais': empresa.pais,
                'telefono': empresa.telefono,
                'whatsapp': empresa.whatsapp,
                'correo': empresa.email,
            },
        )
        return company


class BrandingSettings(models.Model):
    """Identidad visual de la empresa (logos, colores, tema)."""

    class Tema(models.TextChoices):
        CLARO = 'claro', 'Claro'
        OSCURO = 'oscuro', 'Oscuro'
        AUTO = 'auto', 'Automático'

    company = models.OneToOneField(
        Company, on_delete=models.CASCADE, related_name='identidad_visual',
    )
    logo_principal = models.ImageField(
        'Logo principal', upload_to='empresa/logos/', blank=True, null=True,
        help_text='Usado en el dashboard, PDF y correo electrónico.',
    )
    logo_impresion = models.ImageField(
        'Logo para impresión', upload_to='empresa/logos/', blank=True, null=True,
        help_text='Versión optimizada (monocromática) para impresión térmica.',
    )
    favicon = models.ImageField('Favicon', upload_to='empresa/favicon/', blank=True, null=True)
    color_primario = models.CharField('Color primario', max_length=7, default='#2563eb')
    color_secundario = models.CharField('Color secundario', max_length=7, default='#9333ea')
    color_botones = models.CharField('Color de botones', max_length=7, default='#2563eb')
    tema = models.CharField('Tema', max_length=10, choices=Tema.choices, default=Tema.CLARO)

    class MenuLateral(models.TextChoices):
        FIJO = 'fijo', 'Siempre visible'
        FLOTANTE = 'flotante', 'Oculto (aparece al pasar el mouse)'

    menu_lateral = models.CharField(
        'Menú lateral', max_length=10, choices=MenuLateral.choices,
        default=MenuLateral.FIJO,
        help_text='En computadores el menú puede quedar fijo o permanecer oculto. '
                  'En tablets y celulares siempre se abre con el botón de menú.',
    )

    class Meta:
        verbose_name = 'Identidad Visual'
        verbose_name_plural = 'Identidad Visual'

    def __str__(self):
        return f'Identidad visual de {self.company}'


class InvoiceSettings(models.Model):
    """Configuración de facturación y resolución DIAN."""

    class TipoDocumento(models.TextChoices):
        FACTURA_VENTA = 'factura_venta', 'Factura de Venta'
        POS = 'pos', 'Documento POS'
        NOTA_CREDITO = 'nota_credito', 'Nota Crédito'
        NOTA_DEBITO = 'nota_debito', 'Nota Débito'

    company = models.OneToOneField(
        Company, on_delete=models.CASCADE, related_name='facturacion',
    )
    prefijo_facturacion = models.CharField('Prefijo de facturación', max_length=10, blank=True)
    consecutivo_inicial = models.PositiveIntegerField('Consecutivo inicial', default=1)
    consecutivo_actual = models.PositiveIntegerField('Consecutivo actual', default=1)
    resolucion_dian = models.CharField('Resolución DIAN', max_length=50, blank=True)
    fecha_resolucion = models.DateField('Fecha de resolución', null=True, blank=True)
    fecha_vencimiento_resolucion = models.DateField(
        'Fecha de vencimiento de la resolución', null=True, blank=True,
    )
    tipo_documento = models.CharField(
        'Tipo de documento', max_length=20,
        choices=TipoDocumento.choices, default=TipoDocumento.FACTURA_VENTA,
    )
    nota_legal = models.TextField('Nota legal', blank=True)
    politica_devolucion = models.TextField('Política de devolución', blank=True)
    mensaje_agradecimiento = models.CharField('Mensaje de agradecimiento', max_length=255, blank=True)
    condiciones_servicio_tecnico = models.TextField(
        'Condiciones de garantía (Servicio Técnico)', blank=True,
        default='Garantía de 30 días calendario sobre el repuesto instalado. '
                'No cubre daños por mal uso, humedad o intervención de terceros.',
        help_text='Texto que se muestra en el pie del recibo de servicio técnico.',
    )

    class Meta:
        verbose_name = 'Configuración de Facturación'
        verbose_name_plural = 'Configuración de Facturación'

    def __str__(self):
        return f'Facturación de {self.company}'


class SalesSettings(models.Model):
    """Configuración del comportamiento del módulo de Ventas."""

    company = models.OneToOneField(
        Company, on_delete=models.CASCADE, related_name='ventas_config',
    )
    permitir_venta_sin_stock = models.BooleanField('Permitir vender sin stock', default=False)
    aplicar_iva_defecto = models.BooleanField('Aplicar IVA por defecto', default=True)
    iva_defecto_porcentaje = models.DecimalField(
        'IVA por defecto (%)', max_digits=5, decimal_places=2, default=19,
    )
    redondear_precios = models.BooleanField('Redondear precios', default=False)
    mostrar_imagen_producto = models.BooleanField('Mostrar imagen del producto', default=True)
    mostrar_codigo_barras = models.BooleanField('Mostrar código de barras', default=True)
    mostrar_descuento = models.BooleanField('Mostrar descuento', default=True)
    mostrar_desglose_servicio_tecnico = models.BooleanField(
        'Mostrar desglose de mano de obra y repuestos en facturas de Servicio Técnico',
        default=False,
        help_text=(
            'Desactivado (recomendado): la factura generada al facturar una '
            'reparación muestra un único concepto de servicio con el precio '
            'final. Activado: se listan por separado la mano de obra y cada '
            'repuesto utilizado, igual que en una venta normal.'
        ),
    )

    class Meta:
        verbose_name = 'Configuración de Ventas'
        verbose_name_plural = 'Configuración de Ventas'

    def __str__(self):
        return f'Configuración de ventas de {self.company}'


class PrintSettings(models.Model):
    """Configuración de impresión de tickets/facturas."""

    class TamanoTicket(models.TextChoices):
        MM58 = '58mm', '58 mm'
        MM80 = '80mm', '80 mm'
        CARTA = 'carta', 'Carta'

    company = models.OneToOneField(
        Company, on_delete=models.CASCADE, related_name='impresion',
    )
    tamano_ticket = models.CharField(
        'Tamaño de ticket', max_length=10,
        choices=TamanoTicket.choices, default=TamanoTicket.MM80,
    )
    margenes = models.CharField(
        'Márgenes (mm)', max_length=50, default='5,5,5,5',
        help_text='Formato: superior,inferior,izquierdo,derecho',
    )
    fuente_ticket = models.PositiveSmallIntegerField('Tamaño de letra del ticket (pt)', default=9)
    auto_imprimir_pos = models.BooleanField('Abrir impresión al confirmar una venta POS', default=False)
    ticket_observaciones = models.BooleanField('Mostrar observaciones de la venta', default=True)
    ticket_telefono_cliente = models.BooleanField('Mostrar teléfono del cliente', default=True)
    condiciones_garantia_venta = models.TextField('Condiciones de garantía de ventas', blank=True)
    mostrar_logo = models.BooleanField('Mostrar logo', default=True)
    mostrar_qr = models.BooleanField(
        'Mostrar QR en factura de venta', default=False,
        help_text=(
            'Aplica solo al comprobante de venta. En la orden de servicio '
            'técnico el QR de consulta (estado y fotos) siempre se muestra, '
            'porque ahí no es decorativo: es la forma en que el cliente '
            'hace seguimiento a su reparación.'
        ),
    )
    mostrar_codigo_barras = models.BooleanField('Mostrar código de barras', default=False)
    copias_defecto = models.PositiveSmallIntegerField('Copias por defecto', default=1)

    class Meta:
        verbose_name = 'Configuración de Impresión'
        verbose_name_plural = 'Configuración de Impresión'

    def __str__(self):
        return f'Configuración de impresión de {self.company}'


class WhatsAppSettings(models.Model):
    """Configuración de mensajes automáticos por WhatsApp."""

    company = models.OneToOneField(
        Company, on_delete=models.CASCADE, related_name='whatsapp_config',
    )
    numero_principal = models.CharField('Número principal', max_length=30, blank=True)
    mensaje_venta = models.TextField(
        'Mensaje automático de venta', blank=True,
        default='Hola {cliente}, gracias por tu compra #{numero}. Total: {total}.',
    )
    mensaje_reparacion = models.TextField(
        'Mensaje automático de reparación', blank=True,
        default='Hola {cliente}, tu equipo (orden {numero}) ha cambiado de estado: {estado}.',
    )
    mensaje_garantia = models.TextField(
        'Mensaje automático de garantía', blank=True,
        default='Hola {cliente}, tu garantía para el producto {producto} vence el {fecha_vencimiento}.',
    )

    class Meta:
        verbose_name = 'Configuración de WhatsApp'
        verbose_name_plural = 'Configuración de WhatsApp'

    def __str__(self):
        return f'Configuración de WhatsApp de {self.company}'


class EmailSettings(models.Model):
    """Configuración de envío de correo electrónico."""

    company = models.OneToOneField(
        Company, on_delete=models.CASCADE, related_name='correo_config',
    )
    nombre_remitente = models.CharField('Nombre remitente', max_length=150, blank=True)
    correo_remitente = models.EmailField('Correo remitente', blank=True)
    firma = models.TextField('Firma', blank=True)
    plantilla_html = models.TextField(
        'Plantilla HTML', blank=True,
        help_text='Plantilla base reutilizable para los correos enviados por el sistema.',
    )

    class Meta:
        verbose_name = 'Configuración de Correo'
        verbose_name_plural = 'Configuración de Correo'

    def __str__(self):
        return f'Configuración de correo de {self.company}'


class PaymentMethod(models.Model):
    """Método de pago configurable de una empresa (tenant).

    Reemplaza la lista fija que antes vivía como `sales.Sale.MetodoPago`
    (TextChoices hardcodeada): el administrador/dueño del negocio ahora
    puede crear, editar, activar/desactivar y eliminar métodos desde
    Configuración → Métodos de pago, y el modal "Confirmar Venta" del
    POS los ofrece dinámicamente (ver templates/sales/sale_form.html y
    static/js/sale_form.js).

    Aislamiento multiempresa: cada fila pertenece a una sola `Company`
    (una por empresa, ver `Company.para_empresa`), así que los
    querysets siempre deben filtrarse por `company` (o por
    `company__empresa`), igual que el resto de sub-modelos de
    configuración de esta app.

    `codigo` identifica métodos "de sistema" que el backend reconoce
    por su comportamiento especial y no por su nombre editable:
    - `'efectivo'`: el único que suma al saldo físico de caja
      (`afecta_caja=True` por defecto; ver `Sale.monto_pagado_con` y
      `cashregister.services.registrar_venta_en_caja`).
    - `'credito'`: el único que descuenta cupo de crédito del cliente
      (ver `sales.views.sale_create`).
    Un método nuevo que el administrador cree con otro nombre (p. ej.
    "Addi", "Bancolombia") no activa ninguno de esos dos comportamientos
    a menos que marque `afecta_caja` manualmente; nunca afecta el cupo
    de crédito salvo que su código sea literalmente `'credito'`.

    Integridad histórica: un método ya usado en `sales.SalePayment` NO
    se puede eliminar (`on_delete=PROTECT` desde `SalePayment`, ver
    sales/models.py); la única forma de retirarlo de circulación es
    desactivarlo (`activo=False`), que lo oculta del POS sin romper
    facturas ya emitidas con él.
    """

    company = models.ForeignKey(
        Company, on_delete=models.CASCADE, related_name='metodos_pago', verbose_name='Empresa',
    )
    nombre = models.CharField('Nombre', max_length=100)
    codigo = models.SlugField(
        'Código', max_length=50, blank=True,
        help_text='Identificador interno (sin espacios ni tildes). Se genera solo a partir del nombre si se deja en blanco.',
    )
    icono = models.CharField(
        'Ícono', max_length=10, blank=True,
        help_text='Emoji o símbolo corto mostrado en los botones del modal de pago (opcional).',
    )
    afecta_caja = models.BooleanField(
        'Afecta caja', default=False,
        help_text='Indica si este método representa entrada de efectivo físico (ej. Efectivo). Solo debería marcarse en métodos realmente en billetes/monedas.',
    )
    activo = models.BooleanField('Activo', default=True)
    tercero_convenio = models.ForeignKey(
        'clients.Client', on_delete=models.PROTECT, null=True, blank=True, related_name='+',
    )
    cuenta_convenio = models.ForeignKey(
        'accounting.CuentaContable', on_delete=models.PROTECT, null=True, blank=True, related_name='+',
    )
    exige_autorizacion = models.BooleanField(default=False)
    exige_voucher = models.BooleanField(default=False)
    exige_beneficiario = models.BooleanField(default=False)
    admite_mixto = models.BooleanField(default=True)
    orden = models.PositiveIntegerField('Orden', default=0)
    fecha_creacion = models.DateTimeField('Fecha de creación', auto_now_add=True)

    class Meta:
        verbose_name = 'Método de pago'
        verbose_name_plural = 'Métodos de pago'
        ordering = ['orden', 'nombre']
        constraints = [
            models.UniqueConstraint(fields=['company', 'codigo'], name='unico_codigo_metodo_pago_por_empresa'),
        ]

    def __str__(self):
        return self.nombre

    def save(self, *args, **kwargs):
        if not self.codigo:
            from django.utils.text import slugify
            self.codigo = slugify(self.nombre)[:50]
        super().save(*args, **kwargs)

    @property
    def es_convenio(self):
        return bool(self.tercero_convenio_id)

    @property
    def en_uso(self):
        """True si el método ya se usó en algún `SalePayment`: en ese
        caso no se puede eliminar físicamente, solo desactivar (ver
        `company.views.payment_method_delete`)."""
        return self.pagos.exists()

    @classmethod
    def crear_predeterminados(cls, company):
        """Carga explícitamente el catálogo histórico en una empresa vacía.

        Se usa para preparar escenarios de prueba con el catálogo anterior.
        """
        if company.metodos_pago.exists():
            return
        # (nombre, codigo, icono, afecta_caja)
        predeterminados = [
            ('Efectivo', 'efectivo', '💵', True),
            ('Tarjeta Débito', 'tarjeta_debito', '💳', False),
            ('Tarjeta Crédito', 'tarjeta_credito', '💳', False),
            ('Transferencia', 'transferencia', '🏦', False),
            ('Nequi', 'nequi', '📱', False),
            ('Daviplata', 'daviplata', '📱', False),
            ('Crédito', 'credito', '📦', False),
        ]
        for orden, (nombre, codigo, icono, afecta_caja) in enumerate(predeterminados):
            cls.objects.create(
                company=company, nombre=nombre, codigo=codigo, icono=icono,
                afecta_caja=afecta_caja, orden=orden,
            )

    @classmethod
    def activos_de(cls, empresa, *, incluir_convenios=False):
        """Métodos de pago activos de la empresa, en el orden de
        despliegue configurado (para el modal de pago del POS). CAJA MAYOR
        no se ofrece: es una cuenta interna de saldo, no un medio con el
        que un cliente pague (ver `company.tesoreria`)."""
        company = Company.para_empresa(empresa)
        metodos = company.metodos_pago.filter(activo=True).exclude(codigo='caja-mayor')
        if not incluir_convenios:
            metodos = metodos.filter(tercero_convenio__isnull=True)
        return metodos.order_by('orden', 'nombre')

    @classmethod
    def por_codigo(cls, empresa, codigo):
        """Devuelve un método existente de la empresa por su código."""
        company = Company.para_empresa(empresa)
        return company.metodos_pago.get(codigo=codigo)


class MovimientoMetodoPago(models.Model):
    """Movimiento del libro de saldo de un método de pago (BANCO
    BANCOLOMBIA, ADDI, CAJA MAYOR, etc.). Cada método de pago de la
    empresa lleva su propio saldo: el saldo es la suma de sus ingresos
    menos la suma de sus egresos (ver `company.tesoreria.saldo`).

    Origen de los movimientos:
    - `cierre_caja`: al cerrarse una sesión de caja se acredita lo
      vendido con cada método; el efectivo neto del día entra a CAJA
      MAYOR (ver `company.tesoreria.acreditar_cierre`). Una sesión
      acredita cada método una sola vez (restricción única).
    - `compra`: una compra de contado pagada con ese método descuenta
      de su saldo.
    - `manual`: ingresos, retiros o saldos iniciales que registra el
      administrador desde Configuración → Métodos de pago.

    `sesion_id` y `compra_id` son referencias simples (sin ForeignKey)
    a propósito: este libro no debe crear dependencias circulares entre
    las apps company, cashregister y purchases.
    """

    class Tipo(models.TextChoices):
        INGRESO = 'ingreso', 'Ingreso'
        EGRESO = 'egreso', 'Egreso'

    class Origen(models.TextChoices):
        CIERRE_CAJA = 'cierre_caja', 'Cierre de caja'
        COMPRA = 'compra', 'Compra'
        MANUAL = 'manual', 'Manual'
        TRASLADO = 'traslado', 'Traslado entre cuentas'
        APERTURA = 'apertura', 'Saldo inicial'

    metodo = models.ForeignKey(
        PaymentMethod, on_delete=models.PROTECT, related_name='movimientos', verbose_name='Método de pago',
    )
    fecha = models.DateField('Fecha', db_index=True)
    tipo = models.CharField('Tipo', max_length=10, choices=Tipo.choices)
    valor = models.DecimalField('Valor', max_digits=14, decimal_places=2)
    concepto = models.CharField('Concepto', max_length=200)
    origen = models.CharField('Origen', max_length=12, choices=Origen.choices, default=Origen.MANUAL)
    sesion_id = models.PositiveIntegerField('Sesión de caja', null=True, blank=True)
    compra_id = models.PositiveIntegerField('Compra', null=True, blank=True)
    usuario = models.ForeignKey(
        'accounts.CustomUser', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='+', verbose_name='Registrado por',
    )
    creado = models.DateTimeField('Creado', auto_now_add=True)

    class Meta:
        verbose_name = 'Movimiento de método de pago'
        verbose_name_plural = 'Movimientos de métodos de pago'
        ordering = ['fecha', 'id']
        constraints = [
            models.UniqueConstraint(
                fields=['metodo', 'sesion_id'],
                condition=models.Q(origen='cierre_caja'),
                name='unico_cierre_por_metodo_y_sesion',
            ),
        ]

    def save(self, *args, **kwargs):
        campos = kwargs.get('update_fields')
        if campos is None or 'concepto' in campos:
            self.concepto = self.concepto.upper()[:200]
        super().save(*args, **kwargs)

    def __str__(self):
        signo = '+' if self.tipo == self.Tipo.INGRESO else '-'
        return f'{self.metodo} {signo}{self.valor} ({self.fecha})'


class MigracionEmpresa(models.Model):
    class Tipo(models.TextChoices):
        CLIENTES = 'clientes', 'Clientes'
        PROVEEDORES = 'proveedores', 'Proveedores'
        COBRAR = 'cobrar', 'Saldos iniciales · Cuentas por cobrar'
        PAGAR = 'pagar', 'Saldos iniciales · Cuentas por pagar'
        TESORERIA = 'tesoreria', 'Saldos iniciales · Caja y bancos'
        CONTABILIDAD = 'contabilidad', 'Saldos iniciales · Apertura contable'

    class Estado(models.TextChoices):
        BORRADOR = 'borrador', 'Pendiente de revisión'
        IMPORTADA = 'importada', 'Importada'

    empresa = models.ForeignKey('tenants.Empresa', on_delete=models.CASCADE, related_name='migraciones_datos')
    creado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='migraciones_cargadas')
    confirmado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='migraciones_confirmadas',
        null=True, blank=True,
    )
    tipo = models.CharField(max_length=20, choices=Tipo.choices)
    estado = models.CharField(max_length=15, choices=Estado.choices, default=Estado.BORRADOR)
    archivo = models.CharField(max_length=255)
    huella = models.CharField(max_length=64)
    fecha_corte = models.DateField(null=True, blank=True)
    creado = models.DateTimeField(auto_now_add=True)
    confirmado = models.DateTimeField(null=True, blank=True)
    encabezados = models.JSONField(default=list)
    cantidad = models.PositiveIntegerField(default=0)
    filas = models.JSONField(default=list)
    mapeo = models.JSONField(default=dict)
    correcciones = models.JSONField(default=dict)
    excluidas = models.JSONField(default=list)
    resultado = models.JSONField(default=dict)

    class Meta:
        ordering = ['-pk']
        constraints = [
            models.UniqueConstraint(fields=['empresa', 'tipo', 'huella'], name='migracion_empresa_archivo_unico'),
        ]


class ConfiguracionIA(models.Model):
    empresa = models.OneToOneField('tenants.Empresa', on_delete=models.CASCADE)
    openai_api_key = models.TextField(blank=True, editable=False)
    escaneo_activo = models.BooleanField(default=True)
    conexion_verificada = models.CharField(max_length=64, blank=True, editable=False)

    class Meta:
        verbose_name = 'Configuración de IA'
        verbose_name_plural = 'Configuraciones de IA'

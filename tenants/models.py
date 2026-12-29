"""
App `tenants` — Fase 1 de la conversión a SaaS Multiempresa.

## Alcance de esta entrega (deliberadamente acotado)

Esta app define el modelo `Empresa` (el "tenant": cada negocio que usa el
ERP) y los modelos de `Plan`/`Suscripcion` que pide la Fase 5, **totalmente
aislados** del resto del sistema: ningún modelo existente (`Sale`, `Product`,
`Client`, `CashSession`, `RepairOrder`, `CustomUser`, etc.) fue tocado, y no
hay ninguna vista, middleware ni URL nueva todavía. Es intencional: agregar
una tabla nueva es una migración 100% segura y reversible (no toca datos
existentes); agregar `empresa_id` a los ~19 modelos que ya tienen datos en
producción y reescribir cada consulta para filtrar por empresa es una
migración de datos real, que si se hace mal deja huérfanos o mezcla
información entre empresas — exactamente lo que las reglas del proyecto
piden evitar ("no romper funcionalidad existente", "cada cambio debe poder
probarse antes de continuar").

Ver `tenants/ROADMAP.md` para el plan detallado y seguro de las Fases 2-7
(cómo se van a enlazar los modelos existentes, el middleware, el registro de
empresas y los planes), pendiente de tu validación antes de tocar cualquier
app que ya está en uso.

## Por qué una app nueva y no reutilizar `company.models.Company`

`company.models.Company` ya existe, pero representa la configuración de
*una única tienda* (nombre comercial, NIT, moneda, impresión, WhatsApp...) —
es un singleton pensado para una sola instalación. El `Empresa` de este
módulo es distinto: es la tabla de *tenants* del SaaS (muchas filas, una por
cliente del ERP). Cuando se implemente la Fase 2, la idea es que cada
`Empresa` tenga su propio `Company` (OneToOne) con su propia configuración,
en vez de fusionar ambos conceptos y arriesgar romper todo lo que ya lee
`Company` como si fuera única.
"""

import uuid

from django.conf import settings
from django.db import models
from django.utils import timezone

from .programas import COMERCIAL, MODALIDADES, PRODUCTOS, Programa


class Alcance(models.TextChoices):
    """Fase N (ver tenants/PLAN_CATALOGO_MAESTRO_MULTIEMPRESA.md): a qué
    empresas queda disponible un registro del catálogo maestro
    (Product/Category/Client/Proveedor). Compartido entre las 4 apps
    para no repetir la misma definición 4 veces. Solo un admin de la
    Empresa Principal puede usar SELECCIONADAS/TODAS — ver
    `accounts.decorators.requiere_empresa_principal` y los formularios
    de creación de cada app."""
    PROPIO = 'propio', 'Solo esta empresa'
    SELECCIONADAS = 'seleccionadas', 'Empresas seleccionadas'
    TODAS = 'todas', 'Todas las empresas'


class ModalidadComercial(models.Model):
    """Plantilla de altas. Las empresas mantienen sus propias activaciones."""
    codigo = models.CharField(max_length=24, primary_key=True, choices=[(m.value, m.label) for m in MODALIDADES])
    modulos = models.ManyToManyField('platform_admin.Modulo', blank=True)

    def __str__(self):
        return self.get_codigo_display()


class Empresa(models.Model):
    """Tenant del SaaS: cada negocio/cliente que usa el ERP.

    Todavía no tiene relación con ningún otro modelo del sistema (eso es la
    Fase 2). Por ahora es una tabla independiente, lista para que Fase 2 le
    agregue el FK `empresa` a cada modelo existente y Fase 4 la cree
    automáticamente desde el formulario de registro.
    """

    class Estado(models.TextChoices):
        PRUEBA = 'prueba', 'Prueba gratuita'
        ACTIVA = 'activa', 'Activa'
        SUSPENDIDA = 'suspendida', 'Suspendida'
        CANCELADA = 'cancelada', 'Cancelada'

    # --- Identidad de la empresa (pedido en Fase 1) ---
    nombre_comercial = models.CharField('Nombre comercial', max_length=150)
    razon_social = models.CharField('Razón social', max_length=200, blank=True)
    programa = models.CharField(max_length=24, choices=Programa.choices, blank=True)
    modalidad_comercial = models.ForeignKey(
        ModalidadComercial, null=True, blank=True, editable=False, on_delete=models.PROTECT,
        related_name='empresas',
    )
    limite_usuarios = models.PositiveIntegerField(null=True, blank=True, verbose_name='Límite de usuarios')
    limite_sucursales = models.PositiveIntegerField(null=True, blank=True, verbose_name='Límite de sucursales')

    @property
    def producto_contratado(self):
        return PRODUCTOS.get(COMERCIAL if self.programa in MODALIDADES else self.programa, 'Sin asignar')

    representante_legal = models.CharField(max_length=150, blank=True)
    dias_aviso_licencia = models.PositiveSmallIntegerField(null=True, blank=True)
    configuracion_inicial_completa = models.BooleanField(default=False)
    asistente_glt_activo = models.BooleanField(default=True)
    nit = models.CharField('NIT', max_length=30, unique=True)

    # --- Ubicación ---
    direccion = models.CharField('Dirección', max_length=200, blank=True)
    ciudad = models.CharField('Ciudad', max_length=100, blank=True)
    departamento = models.CharField('Departamento', max_length=100, blank=True)
    pais = models.CharField('País', max_length=100, default='Colombia')

    # --- Contacto ---
    telefono = models.CharField('Teléfono', max_length=30, blank=True)
    whatsapp = models.CharField('WhatsApp', max_length=30, blank=True)
    email = models.EmailField('Email', blank=True)

    # --- Identidad visual y localización ---
    logo = models.ImageField('Logo', upload_to='tenants/logos/', null=True, blank=True)
    moneda = models.CharField(
        'Moneda', max_length=10, default='COP',
        help_text='Código ISO de la moneda (ej. COP, USD, MXN).',
    )
    zona_horaria = models.CharField(
        'Zona horaria', max_length=50, default='America/Bogota',
        help_text='Nombre de zona horaria de la base de datos tz (ej. America/Bogota).',
    )

    # --- Estado del tenant (también usado por Fase 5 / planes) ---
    estado = models.CharField('Estado', max_length=12, choices=Estado.choices, default=Estado.PRUEBA)

    # --- Multiempresa avanzada (Fase L, ver tenants/PLAN_CATALOGO_MAESTRO_MULTIEMPRESA.md) ---
    es_principal = models.BooleanField(
        'Empresa principal', default=False,
        help_text=(
            'Solo una empresa del sistema puede ser la principal a la vez '
            '(se controla en Empresa.save(), no con un índice único parcial, '
            'para que funcione igual en SQLite y PostgreSQL). Únicamente la '
            'empresa principal puede crear catálogo maestro compartido '
            '(alcance "seleccionadas"/"todas") e iniciar transferencias de '
            'inventario entre empresas.'
        ),
    )
    empresa_principal = models.ForeignKey(
        'self', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='sucursales', verbose_name='Matriz (empresa principal)',
        help_text=(
            'A qué empresa matriz pertenece esta sucursal, si aplica (agrupación '
            'visual/organizativa: "GLT Soluciones" con sus sucursales Bogotá, '
            'Medellín, Cúcuta). No otorga acceso ni permisos por sí solo — el '
            'acceso real de cada usuario sigue viniendo de EmpresaAcceso; esto '
            'es solo para que el Superadministrador vea el árbol del grupo '
            'empresarial. Vacío = esta empresa no pertenece a ningún grupo (o '
            'es ella misma la matriz de su propio grupo, ver `es_matriz`).'
        ),
    )

    # --- Slug técnico: identificador corto y único para URLs/subdominios
    # futuros (ej. login por empresa). No lo pidió el enunciado explícito de
    # campos, pero toda tabla de tenants lo necesita tarde o temprano y es
    # más seguro agregarlo ahora (tabla nueva, sin datos) que después
    # (migración sobre datos ya existentes). Se autogenera si no se indica.
    slug = models.SlugField('Identificador (slug)', max_length=60, unique=True, blank=True)

    fecha_creacion = models.DateTimeField('Fecha de creación', auto_now_add=True)

    class Meta:
        verbose_name = 'Empresa'
        verbose_name_plural = 'Empresas'
        ordering = ['nombre_comercial']

    def __str__(self):
        return self.nombre_comercial

    def save(self, *args, **kwargs):
        # El código histórico sigue alimentando el asistente y los indicadores.
        campos = kwargs.get('update_fields')
        if campos is None or 'programa' in campos:
            self.modalidad_comercial_id = self.programa if self.programa in MODALIDADES else None
            if campos is not None:
                kwargs['update_fields'] = {*campos, 'modalidad_comercial'}
        if not self.slug:
            from django.utils.text import slugify
            base = slugify(self.nombre_comercial)[:50] or 'empresa'
            slug = base
            contador = 1
            # Evita colisiones sin depender de una migración de datos previa
            # (tabla nueva, puede estar vacía en el primer save).
            while Empresa.objects.filter(slug=slug).exclude(pk=self.pk).exists():
                contador += 1
                slug = f'{base}-{contador}'
            self.slug = slug

        if self.es_principal:
            from django.db import transaction
            with transaction.atomic():
                Empresa.objects.exclude(pk=self.pk).update(es_principal=False)
                super().save(*args, **kwargs)
            return
        super().save(*args, **kwargs)

    @property
    def esta_activa(self):
        """True si el tenant puede operar (prueba vigente o plan activo).
        Todavía no la usa nada del sistema (eso es Fase 6, en el
        middleware); queda lista para ese momento."""
        return self.estado in (self.Estado.PRUEBA, self.Estado.ACTIVA)

    @property
    def es_matriz(self):
        """True si esta empresa es la cabeza de un grupo (tiene
        sucursales colgando de ella vía `empresa_principal`), sin
        importar si ella misma tiene una matriz o no."""
        return self.sucursales.exists()

    @property
    def grupo_empresarial(self):
        """Lista [matriz, sucursal1, sucursal2, ...] del grupo al que
        pertenece esta empresa (incluyéndose a sí misma). Si esta
        empresa no tiene `empresa_principal` ni sucursales propias,
        devuelve solo `[self]` (no pertenece a ningún grupo)."""
        matriz = self.empresa_principal or self
        return [matriz, *matriz.sucursales.all()]

    @property
    def numero_en_grupo(self):
        """Número de negocio dentro del grupo: 1 = matriz, 2, 3… = sucursales
        ordenadas por pk. Empresas solas (sin grupo) devuelven 1."""
        matriz = self.empresa_principal or self
        grupo = [matriz, *list(matriz.sucursales.order_by('pk'))]
        try:
            return grupo.index(self) + 1
        except ValueError:
            return 1

    @property
    def tipo_negocio_label(self):
        """Etiqueta legible: Principal o Sucursal."""
        if self.empresa_principal_id:
            return 'Sucursal'
        return 'Principal'



class EmpresaAcceso(models.Model):
    """Acceso multiempresa (Fase L): además de su empresa principal
    (`CustomUser.empresa`, sin cambios), un usuario puede tener acceso
    a otras empresas del mismo grupo — ver `CustomUser.empresas_accesibles`
    en `accounts/models.py` y `tenants/PLAN_CATALOGO_MAESTRO_MULTIEMPRESA.md`
    (sección 7) para el porqué de los dos niveles: el Superadministrador
    vincula qué empresas pertenecen al grupo (creando el `EmpresaAcceso`
    aquí), y la propia Empresa Principal decide, desde `accounts:user_update`,
    cuáles de sus propios usuarios lo usan."""

    usuario = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
        related_name='accesos_empresa', verbose_name='Usuario',
    )
    empresa = models.ForeignKey(
        Empresa, on_delete=models.CASCADE,
        related_name='usuarios_con_acceso', verbose_name='Empresa',
    )
    activo = models.BooleanField(
        'Activo', default=True,
        help_text='Si se desactiva, el usuario deja de poder cambiar a esta empresa (sin borrar el historial de quién se lo otorgó).',
    )
    rol = models.CharField(
        'Rol en esta empresa', max_length=20, blank=True,
        help_text=(
            'Rol que tiene el usuario específicamente en esta empresa (ej. '
            'Administrador en la Principal, Vendedor en Bogotá). Vacío = usa '
            'su rol global (CustomUser.role) también en esta empresa. Ver '
            '`request.rol_en_empresa` en tenants/middleware.py.'
        ),
    )
    otorgado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='+', verbose_name='Otorgado por',
    )
    fecha_otorgado = models.DateTimeField('Fecha de otorgamiento', auto_now_add=True)

    class Meta:
        verbose_name = 'Acceso a empresa'
        verbose_name_plural = 'Accesos a empresas'
        unique_together = [('usuario', 'empresa')]
        ordering = ['-fecha_otorgado']

    def __str__(self):
        return f'{self.usuario} → {self.empresa}'


class Plan(models.Model):
    """Catálogo de planes del SaaS (Fase 5). Sin cobros todavía: solo deja
    modelado qué límites tiene cada plan, para que cuando se active la
    facturación de suscripciones no haya que rediseñar el modelo de datos.
    """

    class Codigo(models.TextChoices):
        PRUEBA = 'prueba', 'Prueba gratuita'
        BASICO = 'basico', 'Básico'
        PROFESIONAL = 'profesional', 'Profesional'
        EMPRESARIAL = 'empresarial', 'Empresarial'

    codigo = models.CharField('Plan', max_length=15, choices=Codigo.choices, unique=True)
    nombre_comercial = models.CharField('Nombre a mostrar', max_length=60, blank=True)
    precio_mensual = models.DecimalField(
        'Precio mensual', max_digits=12, decimal_places=2, default=0,
        help_text='Informativo por ahora: todavía no hay cobros (ver Fase 5).',
    )
    max_usuarios = models.PositiveIntegerField(
        'Máximo de usuarios', null=True, blank=True, help_text='Vacío = sin límite.',
    )
    max_api_por_dia = models.PositiveIntegerField('Solicitudes de API por día', default=0)
    max_facturas_mes = models.PositiveIntegerField(
        'Máximo de facturas por mes', null=True, blank=True, help_text='Vacío = sin límite.',
    )
    duracion_prueba_dias = models.PositiveIntegerField(
        'Duración de la prueba gratuita (días)', default=15,
        help_text='Solo aplica al plan de prueba.',
    )
    modulos = models.ManyToManyField(
        'platform_admin.Modulo', related_name='planes', blank=True, verbose_name='Módulos incluidos',
        help_text=(
            'Módulos que trae este plan por defecto al asignarlo a una empresa. '
            'El Superadministrador puede activar/desactivar módulos puntuales por '
            'empresa después, sin depender de esto (ver platform_admin.EmpresaModulo).'
        ),
    )
    activo = models.BooleanField('Disponible para nuevos registros', default=True)

    class Meta:
        verbose_name = 'Plan'
        verbose_name_plural = 'Planes'
        ordering = ['precio_mensual']

    def __str__(self):
        return self.nombre_comercial or self.get_codigo_display()


class Suscripcion(models.Model):
    """Suscripción de una `Empresa` a un `Plan` (Fase 5). Un histórico simple
    (una fila por período/cambio de plan) en vez de guardar el plan
    directamente en `Empresa`, para no perder el historial cuando una
    empresa cambie de plan más adelante.
    """

    class Estado(models.TextChoices):
        PRUEBA = 'prueba', 'En prueba'
        ACTIVA = 'activa', 'Activa'
        VENCIDA = 'vencida', 'Vencida'
        CANCELADA = 'cancelada', 'Cancelada'

    empresa = models.ForeignKey(
        Empresa, on_delete=models.CASCADE, related_name='suscripciones', verbose_name='Empresa',
    )
    plan = models.ForeignKey(
        Plan, on_delete=models.PROTECT, related_name='suscripciones', verbose_name='Plan',
    )
    estado = models.CharField('Estado', max_length=12, choices=Estado.choices, default=Estado.PRUEBA)
    fecha_inicio = models.DateTimeField('Fecha de inicio', default=timezone.now)
    fecha_fin = models.DateTimeField(
        'Fecha de fin', null=True, blank=True,
        help_text='Fin de la prueba o del período pagado. Vacío = sin fecha definida todavía.',
    )
    creada_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='suscripciones_creadas', verbose_name='Creada por',
    )
    fecha_creacion = models.DateTimeField('Fecha de creación', auto_now_add=True)
    condiciones_contratadas = models.JSONField(default=dict, blank=True, editable=False)

    def save(self, *args, **kwargs):
        if self._state.adding and not self.condiciones_contratadas:
            self.condiciones_contratadas = {
                'nombre': str(self.plan),
                'precio_mensual': str(self.plan.precio_mensual),
                'max_usuarios': self.plan.max_usuarios,
                'max_facturas_mes': self.plan.max_facturas_mes,
                'max_api_por_dia': self.plan.max_api_por_dia,
            }
        super().save(*args, **kwargs)

    class Meta:
        verbose_name = 'Suscripción'
        verbose_name_plural = 'Suscripciones'
        ordering = ['-fecha_creacion']

    def __str__(self):
        return f'{self.empresa} — {self.plan} ({self.get_estado_display()})'


class RegistroEmpresaPendiente(models.Model):
    """Solicitud de alta pública y constancia de verificación de correo."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    propietario = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='registro_empresa',
    )
    empresa = models.OneToOneField(Empresa, on_delete=models.CASCADE, related_name='registro_publico')
    correo = models.EmailField()
    motivos = models.JSONField(default=list)
    recibir_actualizaciones = models.BooleanField(default=False)
    detalles = models.TextField(blank=True)
    verificado_en = models.DateTimeField(null=True, blank=True)


class IntentosRegistroEmpresa(models.Model):
    """Límite de solicitudes compartido por los procesos del ERP."""

    clave = models.CharField(max_length=96, primary_key=True)
    ventana = models.BigIntegerField(db_index=True)
    total = models.PositiveSmallIntegerField(default=0)


class AsistenteEmpresa(models.Model):
    class Estado(models.TextChoices):
        PENDIENTE = 'pendiente', 'Pendiente'
        PROGRESO = 'progreso', 'En progreso'
        COMPLETADO = 'completado', 'Completado'

    empresa = models.OneToOneField(Empresa, related_name='asistente_inicial', on_delete=models.CASCADE)
    estado = models.CharField(max_length=12, choices=Estado.choices, default=Estado.PENDIENTE)
    paso = models.CharField(max_length=32, default='empresa')
    completados = models.JSONField(default=list)
    omitidos = models.JSONField(default=list)
    finalizado = models.DateTimeField(null=True, blank=True)
    actualizado = models.DateTimeField(auto_now=True)
    actualizado_por = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
    fecha_corte = models.DateField(null=True, blank=True)
    anterior_al_asistente = models.BooleanField(default=False)


from .saas_models import ConsumoAPI, CredencialAPI, Licencia, PagoSuscripcion, SolicitudServicio  # noqa: E402,F401


class AsistenteGLTRegistro(models.Model):
    empresa = models.ForeignKey(Empresa, on_delete=models.CASCADE)
    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    pregunta = models.CharField(max_length=400)
    consulta = models.CharField(max_length=50, blank=True)
    resultado = models.CharField(max_length=24, blank=True)
    creado = models.DateTimeField(auto_now_add=True)
    oculto = models.BooleanField(default=False)

    class Meta:
        indexes = [
            models.Index(fields=('empresa', 'creado')),
            models.Index(fields=('empresa', 'usuario', 'creado')),
        ]

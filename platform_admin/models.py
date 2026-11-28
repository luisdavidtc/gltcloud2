"""
Modelos de `platform_admin` — Fase A del plan GLT ERP Cloud
(ver /tenants/PLAN_GLT_ERP_CLOUD.md).

Esta app reúne todo lo que administra el **Superadministrador de la
plataforma** sobre las empresas (tenants), separado a propósito de
`tenants` (que solo modela "qué es una Empresa", "qué es un Plan" y "qué
es una Suscripción" — la identidad del tenant) y de cualquier app de
negocio (`sales`, `inventory`, etc. — lo que cada empresa opera).

Fase A es intencionalmente **solo modelos, aditivos, sin vistas
todavía**: no depende de nada que no exista y no puede romper ninguna
funcionalidad actual, porque no la toca. Las vistas del panel
`/superadmin/` que usan estos modelos llegan en la Fase C.
"""

from django.conf import settings
from django.db import models


class Modulo(models.Model):
    """Catálogo de módulos que el ERP puede ofrecer (Inventario, Compras,
    Ventas, Caja, Clientes, Proveedores, CRM, Contabilidad, Restaurante,
    Mobile, Retail, Food, Producción, Nómina, API, Reportes...).

    Es el catálogo global — no depende de ninguna empresa. Qué módulos
    tiene activos *cada* empresa se modela en `EmpresaModulo`.
    """

    codigo = models.SlugField('Código', max_length=40, unique=True)
    nombre = models.CharField('Nombre', max_length=80)
    descripcion = models.TextField('Descripción', blank=True)
    icono = models.CharField(
        'Ícono', max_length=40, blank=True,
        help_text='Clase de Bootstrap Icons, ej. "bi-box-seam" (opcional, solo visual).',
    )
    disponible = models.BooleanField(
        'Disponible para asignar', default=True,
        help_text='Si se desmarca, deja de ofrecerse para nuevas activaciones sin afectar a las empresas que ya lo tienen.',
    )
    orden = models.PositiveIntegerField('Orden de visualización', default=0)

    class Meta:
        verbose_name = 'Módulo'
        verbose_name_plural = 'Módulos'
        ordering = ['orden', 'nombre']

    def __str__(self):
        return self.nombre


class EmpresaModulo(models.Model):
    """Activación de un módulo para una empresa puntual. Solo el
    Superadministrador puede crear/editar estas filas (se hace cumplir en
    las vistas de la Fase C, no aquí — este modelo es solo el dato).

    Independiente del `Plan` contratado: el plan define qué módulos trae
    *por defecto* al asignarlo (`Plan.modulos`, ver tenants/models.py),
    pero el Superadministrador puede activar o desactivar módulos
    puntuales por empresa sin tener que cambiarle el plan.
    """

    empresa = models.ForeignKey(
        'tenants.Empresa', on_delete=models.CASCADE, related_name='modulos_activos', verbose_name='Empresa',
    )
    modulo = models.ForeignKey(Modulo, on_delete=models.PROTECT, related_name='empresas', verbose_name='Módulo')
    activo = models.BooleanField('Activo', default=True)
    fecha_activacion = models.DateTimeField('Fecha de activación', auto_now_add=True)
    activado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='modulos_activados', verbose_name='Activado por',
    )

    class Meta:
        verbose_name = 'Módulo activado'
        verbose_name_plural = 'Módulos activados por empresa'
        unique_together = [('empresa', 'modulo')]
        ordering = ['empresa__nombre_comercial', 'modulo__orden']

    def __str__(self):
        estado = 'activo' if self.activo else 'inactivo'
        return f'{self.modulo} ({estado}) — {self.empresa}'


class ConsentimientoAceptado(models.Model):
    """Evidencia de que una empresa aceptó un documento legal (términos y
    condiciones, política de tratamiento de datos, contrato SaaS).

    No se sobrescribe ni se actualiza una aceptación existente: cada
    aceptación es una fila nueva (por ejemplo, si el contrato se
    actualiza y hay que volver a aceptarlo), así que el registro
    histórico completo de qué se aceptó y cuándo nunca se pierde.
    """

    class Tipo(models.TextChoices):
        TERMINOS = 'terminos', 'Términos y condiciones'
        TRATAMIENTO_DATOS = 'tratamiento_datos', 'Política de tratamiento de datos'
        CONTRATO_SAAS = 'contrato_saas', 'Contrato SaaS'

    empresa = models.ForeignKey(
        'tenants.Empresa', on_delete=models.CASCADE, related_name='consentimientos', verbose_name='Empresa',
    )
    tipo = models.CharField('Documento aceptado', max_length=20, choices=Tipo.choices)
    version = models.CharField(
        'Versión del documento', max_length=20, blank=True,
        help_text='Opcional: identificador de versión del documento aceptado (ej. "2026-01").',
    )
    usuario = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='consentimientos_aceptados', verbose_name='Usuario que aceptó',
    )
    fecha_hora = models.DateTimeField('Fecha y hora', auto_now_add=True)
    direccion_ip = models.GenericIPAddressField('Dirección IP', null=True, blank=True)

    class Meta:
        verbose_name = 'Consentimiento aceptado'
        verbose_name_plural = 'Consentimientos aceptados'
        ordering = ['-fecha_hora']

    def __str__(self):
        return f'{self.empresa} aceptó {self.get_tipo_display()} el {self.fecha_hora:%d/%m/%Y}'


class AccesoSoporte(models.Model):
    """Registro de cada vez que alguien de soporte técnico (incluido el
    Superadministrador) entra a ver información comercial de una empresa.
    Por defecto el Superadministrador NO navega los datos de los
    clientes; esta fila es la que deja constancia de la excepción, con
    motivo y duración, visible para la empresa (Fase C/J del plan).
    """

    empresa = models.ForeignKey(
        'tenants.Empresa', on_delete=models.CASCADE, related_name='accesos_soporte', verbose_name='Empresa',
    )
    usuario_soporte = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='accesos_soporte_realizados', verbose_name='Usuario de soporte',
    )
    motivo = models.TextField('Motivo del acceso')
    fecha_hora_inicio = models.DateTimeField('Inicio', auto_now_add=True)
    fecha_hora_fin = models.DateTimeField('Fin', null=True, blank=True)

    class Meta:
        verbose_name = 'Acceso de soporte'
        verbose_name_plural = 'Accesos de soporte'
        ordering = ['-fecha_hora_inicio']

    def __str__(self):
        return f'{self.usuario_soporte} → {self.empresa} ({self.fecha_hora_inicio:%d/%m/%Y %H:%M})'

    @property
    def duracion(self):
        """Duración del acceso, o None si la sesión de soporte sigue
        abierta (todavía no tiene `fecha_hora_fin`)."""
        if not self.fecha_hora_fin:
            return None
        return self.fecha_hora_fin - self.fecha_hora_inicio


class RegistroAuditoria(models.Model):
    """Bitácora genérica y liviana de acciones administrativas de la
    plataforma (ej. "el Superadministrador desactivó el módulo Compras de
    la empresa X", "se cambió el plan de la empresa Y").

    No reemplaza a `AuditedHistoricalRecords` (usado en `Proveedor`, que
    guarda una copia completa de cada versión del registro): esta tabla
    es para eventos puntuales de administración de la plataforma que no
    justifican una tabla espejo por modelo. Nunca se borra ninguna fila
    de aquí (no hay vista ni comando que haga `.delete()` sobre este
    modelo).
    """

    empresa = models.ForeignKey(
        'tenants.Empresa', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='eventos_auditoria', verbose_name='Empresa',
        help_text='Vacío si la acción fue a nivel de plataforma y no de una empresa puntual (ej. editar el catálogo de módulos).',
    )
    usuario = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='eventos_auditoria', verbose_name='Usuario',
    )
    accion = models.CharField(
        'Acción', max_length=120,
        help_text='Descripción corta y legible de la acción, ej. "Desactivó el módulo Compras".',
    )
    modelo = models.CharField(
        'Modelo afectado', max_length=100, blank=True,
        help_text='Ej. "tenants.Empresa" (opcional, para acciones que no correspondan a un modelo puntual).',
    )
    objeto_id = models.CharField('ID del objeto afectado', max_length=50, blank=True)
    valor_anterior = models.JSONField('Valor anterior', null=True, blank=True)
    valor_nuevo = models.JSONField('Valor nuevo', null=True, blank=True)
    fecha_hora = models.DateTimeField('Fecha y hora', auto_now_add=True)

    class Meta:
        verbose_name = 'Registro de auditoría'
        verbose_name_plural = 'Registros de auditoría'
        ordering = ['-fecha_hora']

    def __str__(self):
        return f'{self.fecha_hora:%d/%m/%Y %H:%M} — {self.usuario} — {self.accion}'


class MensajePlataforma(models.Model):
    """Aviso (pop-up) que el Superadministrador envía a los usuarios de una o
    varias empresas: novedades, mantenimientos, etc. Se muestra una vez al
    entrar al ERP y reaparece en cada nuevo ingreso hasta que el usuario lo
    cierre con la X (ver `MensajeDescartado`) o termine la vigencia.

    La imagen vive en la base de datos (ya reducida y en WebP) porque en
    producción los archivos subidos no persisten; se incrusta en el pop-up
    como data URI. El texto es plano (se escapa al mostrarlo, con enlaces
    automáticos): nunca se renderiza HTML escrito por nadie.
    """

    class Estado(models.TextChoices):
        BORRADOR = 'borrador', 'Borrador'
        PUBLICADO = 'publicado', 'Publicado'
        PAUSADO = 'pausado', 'Pausado'
        ARCHIVADO = 'archivado', 'Archivado'

    titulo = models.CharField('Título', max_length=150)
    contenido = models.TextField('Mensaje', max_length=3000, blank=True)
    imagen_datos = models.BinaryField('Imagen', null=True, blank=True, editable=False)
    imagen_mime = models.CharField(max_length=30, blank=True, editable=False)
    video_url = models.URLField('Video (enlace)', max_length=300, blank=True)
    boton_texto = models.CharField('Texto del botón', max_length=40, blank=True)
    boton_url = models.URLField('Enlace del botón', max_length=300, blank=True)

    todas_las_empresas = models.BooleanField('Todas las empresas', default=False)
    empresas = models.ManyToManyField(
        'tenants.Empresa', blank=True, related_name='mensajes_plataforma', verbose_name='Empresas',
    )
    roles = models.CharField(
        'Roles', max_length=120, blank=True,
        help_text='Códigos de rol separados por coma; vacío = todos los roles.',
    )
    dias_vigencia = models.PositiveSmallIntegerField('Días de vigencia', default=7)

    estado = models.CharField('Estado', max_length=10, choices=Estado.choices, default=Estado.BORRADOR)
    fecha_publicacion = models.DateTimeField('Publicado', null=True, blank=True)
    fecha_fin = models.DateTimeField('Vence', null=True, blank=True)
    creado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='mensajes_plataforma_creados',
    )
    fecha_creacion = models.DateTimeField('Creado', auto_now_add=True)

    class Meta:
        verbose_name = 'Mensaje de plataforma'
        verbose_name_plural = 'Mensajes de plataforma'
        ordering = ['-fecha_creacion', '-id']

    def __str__(self):
        return self.titulo

    # --- roles ---
    @property
    def roles_lista(self):
        return [r for r in self.roles.split(',') if r]

    # --- imagen / video ---
    @property
    def imagen_data_uri(self):
        if not self.imagen_datos:
            return ''
        import base64
        return f'data:{self.imagen_mime or "image/webp"};base64,{base64.b64encode(bytes(self.imagen_datos)).decode()}'

    @property
    def video(self):
        """('iframe', url_embebida) | ('video', url_directa) | None."""
        from urllib.parse import parse_qs, urlparse
        if not self.video_url:
            return None
        u = urlparse(self.video_url)
        host = (u.hostname or '').lower().removeprefix('www.')
        if host in ('youtube.com', 'm.youtube.com'):
            vid = parse_qs(u.query).get('v', [''])[0]
            if not vid and u.path.startswith(('/embed/', '/shorts/')):
                vid = u.path.split('/')[2] if len(u.path.split('/')) > 2 else ''
            return ('iframe', f'https://www.youtube.com/embed/{vid}') if vid else None
        if host == 'youtu.be':
            vid = u.path.strip('/')
            return ('iframe', f'https://www.youtube.com/embed/{vid}') if vid else None
        if host == 'vimeo.com':
            vid = u.path.strip('/').split('/')[0]
            return ('iframe', f'https://player.vimeo.com/video/{vid}') if vid.isdigit() else None
        if u.path.lower().endswith(('.mp4', '.webm')):
            return ('video', self.video_url)
        return None

    # --- ciclo de vida ---
    @property
    def vigente(self):
        from django.utils import timezone
        return self.estado == self.Estado.PUBLICADO and self.fecha_fin is not None and self.fecha_fin > timezone.now()

    def publicar(self):
        """Publica (o reanuda un pausado todavía vigente sin ampliar su plazo)."""
        from datetime import timedelta
        from django.utils import timezone
        ahora = timezone.now()
        if not (self.estado == self.Estado.PAUSADO and self.fecha_fin and self.fecha_fin > ahora):
            self.fecha_publicacion = ahora
            self.fecha_fin = ahora + timedelta(days=self.dias_vigencia)
        self.estado = self.Estado.PUBLICADO
        self.save(update_fields=['estado', 'fecha_publicacion', 'fecha_fin'])

    @classmethod
    def pendientes_para(cls, usuario, empresa, rol):
        """Mensajes vigentes dirigidos a este usuario (por empresa y rol) que
        todavía no cerró."""
        from django.db.models import Q
        from django.utils import timezone
        qs = cls.objects.filter(
            estado=cls.Estado.PUBLICADO, fecha_fin__gt=timezone.now(),
        ).filter(Q(todas_las_empresas=True) | Q(empresas=empresa)).exclude(descartes__usuario=usuario).distinct()
        return [m for m in qs.order_by('-fecha_publicacion')
                if not m.roles_lista or rol in m.roles_lista]


class MensajeDescartado(models.Model):
    """Un usuario cerró (X) un mensaje: no se le vuelve a mostrar. Solo sirve
    para ocultarlo; no se muestra ningún reporte de quién lo vio."""

    mensaje = models.ForeignKey(MensajePlataforma, on_delete=models.CASCADE, related_name='descartes')
    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='mensajes_descartados')
    fecha = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = [('mensaje', 'usuario')]

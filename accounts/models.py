"""
Modelos de la app accounts.

Define el usuario personalizado con roles para el ERP.

Fase B del plan GLT ERP Cloud (ver /tenants/PLAN_GLT_ERP_CLOUD.md):
`Roles` se amplía de 3 a 8 valores. Es un cambio puramente aditivo — los
3 roles que ya existían (`admin`, `vendedor`, `tecnico`) no cambian de
valor ni de comportamiento; los usuarios que ya los tenían asignados
siguen exactamente igual. El Superadministrador de la plataforma
(Fase C) NO es un valor de `role`: se distingue por `is_superuser=True`
(ver `es_admin` más abajo), porque `role` es para roles *dentro* de una
empresa, y el Superadministrador opera la plataforma completa, no una
empresa puntual.

Fase C del plan (panel `/superadmin/`, ver `platform_admin/`): se
agrega el campo `empresa`. El plan original (sección 1.1) dejaba este
campo para la Fase D (middleware), pero la propia Fase C lo necesita de
forma imprescindible para dos de sus requisitos obligatorios: (1) la
regla de seguridad "el panel del Superadministrador solo puede
usarlo un usuario con `is_superuser=True` y `empresa=None`" no se puede
verificar sin este campo, y (2) "al crear una empresa, el sistema debe
crear automáticamente... la asociación entre usuario y empresa" no se
puede persistir sin él. Se adelanta por eso únicamente esta columna del
plan de la Fase D — el middleware `request.empresa` en sí (que
reemplaza a los `tenant_utils.py` temporales de cada app) sigue
perteneciendo a la Fase D, sin cambios.
"""

from django.conf import settings
from django.contrib.auth.models import AbstractUser
from django.db import models
from django.utils import timezone


class CustomUser(AbstractUser):
    """Usuario personalizado con un campo de rol."""

    class Roles(models.TextChoices):
        ADMIN = 'admin', 'Administrador'
        VENDEDOR = 'vendedor', 'Vendedor'
        MESERO = 'mesero', 'Mesero'
        TECNICO = 'tecnico', 'Técnico'
        GERENTE = 'gerente', 'Gerente'
        COMPRAS = 'compras', 'Compras'
        CAJERO = 'cajero', 'Cajero'
        INVENTARIO = 'inventario', 'Inventario'
        CONTADOR = 'contador', 'Contador'
        DOMICILIARIO = 'domiciliario', 'Domiciliario'

    role = models.CharField(
        'Rol',
        max_length=20,
        choices=Roles.choices,
        default=Roles.VENDEDOR,
    )
    telefono = models.CharField('Teléfono', max_length=30, blank=True)
    accesos_rapidos = models.JSONField('Accesos rápidos', null=True, blank=True)
    empresa = models.ForeignKey(
        'tenants.Empresa', on_delete=models.CASCADE, null=True, blank=True,
        related_name='usuarios', verbose_name='Empresa',
        help_text=(
            'Empresa (tenant) a la que pertenece este usuario. Vacío únicamente '
            'para el Superadministrador de la plataforma (is_superuser=True); '
            'todo usuario de una empresa debe tener este campo asignado.'
        ),
    )

    es_dueno = models.BooleanField(
        'Es el Dueño', default=False,
        help_text=(
            'Marca al administrador que es el Dueño de la empresa: tiene acceso '
            'total y es el único que puede editar Roles y privilegios. Solo '
            'tiene efecto si el usuario tiene rol Administrador.'
        ),
    )

    pin_pos_hash = models.CharField(max_length=128, blank=True, editable=False)
    codigo_pos_hash = models.CharField(max_length=128, blank=True, editable=False)

    debe_cambiar_password = models.BooleanField(
        'Debe cambiar la contraseña', default=False,
        help_text=(
            'Se marca automáticamente cuando a este usuario se le asigna una '
            'contraseña temporal (creación de empresa o reseteo desde el panel '
            'del Superadministrador, ver platform_admin/views.py). Mientras esté '
            'en True, el usuario debe fijar su propia contraseña antes de ver '
            'cualquier otra pantalla del ERP (ver accounts/middleware.py).'
        ),
    )

    class Meta:
        verbose_name = 'Usuario'
        verbose_name_plural = 'Usuarios'

    def __str__(self):
        return f'{self.get_full_name() or self.username} ({self.get_role_display()})'

    @property
    def es_admin(self):
        """Indica si el usuario es administrador (rol o superusuario)."""
        return self.role == self.Roles.ADMIN or self.is_superuser

    @property
    def rol_visible(self):
        """Nombre del rol para mostrar en pantalla ('Dueño' si corresponde)."""
        if self.es_dueno and self.role == self.Roles.ADMIN:
            return 'Dueño'
        return self.get_role_display()

    @property
    def es_superadmin_plataforma(self):
        """Indica si el usuario es el Superadministrador de la plataforma
        GLT ERP Cloud (panel `/superadmin/`, Fase C): superusuario **y**
        sin empresa asignada. Se usa en `platform_admin.decorators` para
        proteger todo el panel — ver el porqué de las dos condiciones en
        el docstring de este módulo y en `tenants/PLAN_GLT_ERP_CLOUD.md`
        (sección 1.1)."""
        return bool(self.is_superuser and self.empresa_id is None)

    @property
    def sucursales_gestionadas(self):
        """Sucursales de su empresa matriz que este usuario administra
        automáticamente (Fase 1 de sucursales): si el usuario es
        administrador (rol global `admin`) de una empresa que es matriz
        de otras (`Empresa.empresa_principal`), puede entrar a cada una
        de esas sucursales sin necesitar un `EmpresaAcceso` por
        sucursal — es el "dueño" del grupo. Un usuario que no es admin,
        o cuya empresa no tiene sucursales, no gestiona ninguna (queryset
        vacío). Nunca incluye a la propia matriz ni sucursales de otro
        grupo."""
        from tenants.models import Empresa
        if not self.empresa_id or self.role != self.Roles.ADMIN:
            return Empresa.objects.none()
        return Empresa.objects.filter(empresa_principal_id=self.empresa_id)

    def gestiona_sucursal(self, empresa):
        """True si `empresa` es una sucursal de la matriz de este
        usuario y él es su administrador (ver `sucursales_gestionadas`)."""
        if empresa is None:
            return False
        return self.sucursales_gestionadas.filter(pk=empresa.pk).exists()

    @property
    def empresas_para_login(self):
        """Empresas entre las que se ofrece elegir AL INICIAR SESIÓN:
        su empresa principal más los `EmpresaAcceso` explícitos — sin las
        sucursales gestionadas automáticamente. El dueño siempre inicia
        en su empresa principal y entra a sus sucursales a propósito
        desde Configuración → Sucursales (no se le pregunta en cada
        login)."""
        from tenants.models import Empresa
        ids = set(
            self.accesos_empresa.filter(activo=True).values_list('empresa_id', flat=True)
        )
        if self.empresa_id:
            ids.add(self.empresa_id)
        return Empresa.objects.filter(id__in=ids)

    @property
    def empresas_accesibles(self):
        """Empresas que este usuario puede usar como "empresa activa"
        (Fase L, ver tenants/PLAN_CATALOGO_MAESTRO_MULTIEMPRESA.md,
        sección 7): su empresa principal (`self.empresa`) más las que
        tenga en `EmpresaAcceso` con `activo=True` (un acceso
        desactivado no cuenta, sin necesidad de borrar el historial de
        quién se lo otorgó), más — si es administrador de una matriz —
        sus sucursales (`sucursales_gestionadas`). Se usa en el
        middleware para validar `empresa_activa_id` en cada request, y
        en cualquier formulario que ofrezca una lista de empresas
        (nunca `Empresa.objects.all()` sin filtrar — ver sección 9 del
        plan)."""
        from tenants.models import Empresa
        ids = set(self.empresas_para_login.values_list('id', flat=True))
        ids.update(self.sucursales_gestionadas.values_list('id', flat=True))
        return Empresa.objects.filter(id__in=ids)

    def rol_en(self, empresa):
        """Rol efectivo de este usuario en `empresa` (rol por empresa,
        ver EmpresaAcceso.rol): si `empresa` es su empresa principal
        (`self.empresa`), o si no tiene un `EmpresaAcceso.rol`
        específico para ella, devuelve su rol global (`self.role`).
        Si tiene un rol particular asignado para esa empresa, devuelve
        ese en su lugar. Las sucursales que administra como dueño de la
        matriz las ve siempre como administrador, salvo que exista un
        `EmpresaAcceso.rol` explícito. Nunca lanza excepción por falta
        de acceso — eso ya lo validó el middleware antes de fijar
        `request.empresa`."""
        if empresa is None or empresa.pk == self.empresa_id:
            return self.role
        acceso = self.accesos_empresa.filter(empresa=empresa, activo=True).first()
        if acceso and acceso.rol:
            return acceso.rol
        return self.role


class LoginOTP(models.Model):
    """Código de 6 dígitos emitido para iniciar sesión por correo
    (reemplaza el login por NIT + usuario + contraseña, ver
    `accounts/views.py` y `accounts/otp_login.py`).

    Mismo criterio de seguridad que `security.models.SecurityToken`:
    el código nunca se guarda en texto plano, solo su hash
    irreversible (`codigo_hash`, vía `django.contrib.auth.hashers`).
    Se emite ANTES de que exista una sesión autenticada (el usuario
    todavía no inició sesión — de eso se trata este código), así que
    se asocia por FK a `CustomUser` en vez de a `request.user`.
    """

    usuario = models.ForeignKey(
        'accounts.CustomUser', on_delete=models.CASCADE,
        related_name='login_otps', verbose_name='Usuario',
    )
    email = models.EmailField(
        'Correo', help_text='Snapshot del correo al que se envió, por si el usuario lo cambia después.',
    )
    codigo_hash = models.CharField('Código (cifrado)', max_length=255)
    creado_en = models.DateTimeField('Creado', auto_now_add=True)
    expira_en = models.DateTimeField('Expira')
    usado = models.BooleanField('Usado', default=False)
    usado_en = models.DateTimeField('Usado en', null=True, blank=True)
    intentos_fallidos = models.PositiveSmallIntegerField('Intentos fallidos', default=0)
    ip_solicitud = models.GenericIPAddressField('IP de solicitud', null=True, blank=True)

    class Meta:
        verbose_name = 'Código de acceso (login)'
        verbose_name_plural = 'Códigos de acceso (login)'
        ordering = ['-creado_en']

    def __str__(self):
        return f'{self.email} · {self.creado_en:%Y-%m-%d %H:%M}'

    def esta_vigente(self):
        return not self.usado and timezone.now() < self.expira_en


class TrustedDevice(models.Model):
    """Dispositivo confiable: permite saltarse el OTP en logins
    posteriores desde el mismo navegador (checkbox "No volver a
    solicitar código en este dispositivo").

    Patrón selector/validador (igual que "remember me" de Django o los
    tokens de restablecimiento de contraseña): la cookie del navegador
    guarda `selector:secreto_en_texto_plano`. `selector` es la clave de
    búsqueda en base de datos (no es secreto, permite un `get` directo
    en vez de recorrer todos los dispositivos); `secreto` NUNCA se
    guarda tal cual, solo su hash irreversible en `validador_hash`
    (`django.contrib.auth.hashers`, igual que las contraseñas). Con
    esto, aunque alguien leyera la base de datos completa, no podría
    reconstruir una cookie válida.
    """

    usuario = models.ForeignKey(
        'accounts.CustomUser', on_delete=models.CASCADE,
        related_name='dispositivos_confiables', verbose_name='Usuario',
    )
    selector = models.CharField('Selector', max_length=40, unique=True, db_index=True)
    validador_hash = models.CharField('Validador (cifrado)', max_length=255)
    nombre_dispositivo = models.CharField(
        'Dispositivo', max_length=255, blank=True,
        help_text='Resumen del User-Agent al momento de confiar en este dispositivo (solo informativo).',
    )
    ip_creacion = models.GenericIPAddressField('IP de creación', null=True, blank=True)
    creado_en = models.DateTimeField('Creado', auto_now_add=True)
    ultimo_uso = models.DateTimeField('Último uso', auto_now_add=True)
    expira_en = models.DateTimeField('Expira')
    revocado = models.BooleanField('Revocado', default=False)
    revocado_en = models.DateTimeField('Revocado en', null=True, blank=True)

    class Meta:
        verbose_name = 'Dispositivo confiable'
        verbose_name_plural = 'Dispositivos confiables'
        ordering = ['-ultimo_uso']

    def __str__(self):
        return f'{self.usuario} · {self.nombre_dispositivo or "Dispositivo"} ({self.selector})'

    def esta_vigente(self):
        return not self.revocado and timezone.now() < self.expira_en


class LoginAccessLog(models.Model):
    """Auditoría del login por correo + OTP: un registro por cada
    intento (código enviado, validado, incorrecto, expirado,
    bloqueado, envío fallido, reconocimiento de dispositivo
    confiable, revocación). Mismo criterio que
    `security.models.SecurityAccessLog`: guarda un snapshot del correo
    en texto para que el historial sobreviva aunque el usuario se
    elimine después."""

    class Evento(models.TextChoices):
        CODIGO_ENVIADO = 'codigo_enviado', 'Código enviado'
        VALIDADO = 'validado', 'Acceso concedido'
        CODIGO_INCORRECTO = 'codigo_incorrecto', 'Código incorrecto'
        EXPIRADO = 'expirado', 'Código expirado'
        BLOQUEADO = 'bloqueado', 'Bloqueado por intentos'
        ENVIO_FALLIDO = 'envio_fallido', 'Error al enviar correo'
        SOLICITUD_LIMITADA = 'solicitud_limitada', 'Solicitud de código limitada'
        DISPOSITIVO_RECONOCIDO = 'dispositivo_reconocido', 'Dispositivo confiable reconocido'
        DISPOSITIVO_CONFIADO = 'dispositivo_confiado', 'Dispositivo marcado como confiable'
        DISPOSITIVO_REVOCADO = 'dispositivo_revocado', 'Dispositivo revocado'
        EMPRESA_NO_AUTORIZADA = 'empresa_no_autorizada', 'Intento de acceso a empresa no autorizada'

    usuario = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        null=True, blank=True, related_name='login_access_logs', verbose_name='Usuario',
    )
    email_intentado = models.CharField('Correo (snapshot)', max_length=254, blank=True)
    evento = models.CharField('Evento', max_length=25, choices=Evento.choices)
    ip = models.GenericIPAddressField('IP', null=True, blank=True)
    navegador = models.CharField('Navegador', max_length=255, blank=True)
    fecha_hora = models.DateTimeField('Fecha y hora', auto_now_add=True)

    class Meta:
        verbose_name = 'Registro de acceso (login)'
        verbose_name_plural = 'Auditoría de acceso (login)'
        ordering = ['-fecha_hora']

    def __str__(self):
        return f'{self.email_intentado} · {self.get_evento_display()}'

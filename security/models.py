"""
Modelos de la app `security` (Seguridad + Acceso por Token).

App nueva y desacoplada: no toca ningún modelo existente del ERP.
Se relaciona con `accounts.CustomUser` (quién solicita/valida el
código) y con `tenants.Empresa` (para poder filtrar el historial y la
auditoría por empresa, igual que el resto de apps del proyecto vía
`request.empresa` — ver `security/tenant_utils.py`), pero ninguna app
existente importa nada de `security`: la dependencia va en un solo
sentido, igual que en `purchases` o `providers`.

Cuatro modelos:

- `ModuloProtegido`: catálogo de módulos del sidebar que pueden
  marcarse "Requiere token" / "No requiere token" (pantalla
  Seguridad > Configuración de seguridad). Se siembra con los 8
  módulos iniciales pedidos (todos en No, salvo Contabilidad) en una
  migración de datos (`0002_seed_modulos`), y desde ahí es 100%
  editable por un administrador.

- `SecurityToken`: un código de 6 dígitos emitido para un usuario y un
  módulo. El código en sí **nunca se guarda en texto plano**: se
  guarda con el mismo hash irreversible (PBKDF2, vía
  `django.contrib.auth.hashers`) que usa Django para las contraseñas —
  es la forma correcta de "guardarlo cifrado" para un secreto que solo
  hace falta comparar, nunca leer de vuelta. Expira a los 5 minutos y
  es de un solo uso (`usado`).

- `SecurityAuthorization`: la "sesión temporal de autorización" que se
  crea al validar el código correctamente, vigente 30 minutos, para no
  volver a pedir el código en cada clic dentro de ese lapso.

- `SecurityAccessLog`: registro de auditoría de cada intento (envío de
  código, validación correcta o incorrecta, expiración, bloqueo por
  demasiados intentos), con snapshot de usuario/módulo en texto para
  que el historial sobreviva aunque el usuario o el módulo se borren
  más adelante.
"""

from django.conf import settings
from django.db import models
from django.utils import timezone


class ModuloProtegido(models.Model):
    """Catálogo de módulos del ERP que pueden requerir código de
    verificación por correo para poder entrar (Seguridad >
    Configuración de seguridad)."""

    codigo = models.SlugField('Código', max_length=50, unique=True)
    nombre = models.CharField('Nombre', max_length=100)
    icono = models.CharField(
        'Ícono', max_length=50, default='bi-shield-lock',
        help_text='Clase de Bootstrap Icons usada en el listado de configuración.',
    )
    requiere_token = models.BooleanField('Requiere token', default=False)
    actualizado_en = models.DateTimeField('Actualizado', auto_now=True)
    actualizado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        null=True, blank=True, related_name='+',
        verbose_name='Actualizado por',
    )

    class Meta:
        verbose_name = 'Módulo protegido'
        verbose_name_plural = 'Módulos protegidos'
        ordering = ['nombre']

    def __str__(self):
        return self.nombre


class SecurityToken(models.Model):
    """Código de verificación de 6 dígitos emitido para un usuario y un
    módulo. `codigo_hash` guarda un hash irreversible (nunca el código
    en texto plano); validar consiste en comparar con `check_password`."""

    usuario = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
        related_name='security_tokens', verbose_name='Usuario',
    )
    empresa = models.ForeignKey(
        'tenants.Empresa', on_delete=models.SET_NULL,
        null=True, blank=True, related_name='security_tokens',
        verbose_name='Empresa',
    )
    modulo = models.ForeignKey(
        ModuloProtegido, on_delete=models.CASCADE,
        related_name='tokens', verbose_name='Módulo',
    )
    codigo_hash = models.CharField('Código (cifrado)', max_length=255)
    creado_en = models.DateTimeField('Creado', auto_now_add=True)
    expira_en = models.DateTimeField('Expira')
    usado = models.BooleanField('Usado', default=False)
    usado_en = models.DateTimeField('Usado en', null=True, blank=True)
    intentos_fallidos = models.PositiveSmallIntegerField('Intentos fallidos', default=0)
    ip_solicitud = models.GenericIPAddressField('IP de solicitud', null=True, blank=True)

    class Meta:
        verbose_name = 'Token de acceso'
        verbose_name_plural = 'Tokens emitidos'
        ordering = ['-creado_en']

    def __str__(self):
        return f'{self.usuario} · {self.modulo.codigo} · {self.creado_en:%Y-%m-%d %H:%M}'

    def esta_vigente(self):
        return not self.usado and timezone.now() < self.expira_en

    @property
    def estado(self):
        if self.usado:
            return 'Usado'
        if timezone.now() >= self.expira_en:
            return 'Expirado'
        return 'Vigente'


class SecurityAuthorization(models.Model):
    """Sesión temporal de autorización creada al validar un código
    correctamente: mientras esté vigente (30 minutos por defecto), el
    usuario entra al módulo sin que se le vuelva a pedir el código."""

    usuario = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
        related_name='security_autorizaciones', verbose_name='Usuario',
    )
    empresa = models.ForeignKey(
        'tenants.Empresa', on_delete=models.SET_NULL,
        null=True, blank=True, related_name='security_autorizaciones',
        verbose_name='Empresa',
    )
    modulo = models.ForeignKey(
        ModuloProtegido, on_delete=models.CASCADE,
        related_name='autorizaciones', verbose_name='Módulo',
    )
    autorizado_en = models.DateTimeField('Autorizado', auto_now_add=True)
    expira_en = models.DateTimeField('Expira')
    ip_autorizacion = models.GenericIPAddressField('IP', null=True, blank=True)

    class Meta:
        verbose_name = 'Autorización temporal'
        verbose_name_plural = 'Autorizaciones temporales'
        ordering = ['-autorizado_en']

    def __str__(self):
        return f'{self.usuario} · {self.modulo.codigo} · hasta {self.expira_en:%H:%M}'

    def esta_vigente(self):
        return timezone.now() < self.expira_en


class SecurityAccessLog(models.Model):
    """Auditoría: un registro por cada intento de acceso a un módulo
    protegido (envío de código, validación correcta o incorrecta,
    expiración, bloqueo)."""

    class Resultado(models.TextChoices):
        CODIGO_ENVIADO = 'codigo_enviado', 'Código enviado'
        VALIDADO = 'validado', 'Acceso concedido'
        CODIGO_INCORRECTO = 'codigo_incorrecto', 'Código incorrecto'
        EXPIRADO = 'expirado', 'Código expirado'
        BLOQUEADO = 'bloqueado', 'Bloqueado por intentos'
        ENVIO_FALLIDO = 'envio_fallido', 'Error al enviar correo'

    usuario = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        null=True, blank=True, related_name='security_logs',
        verbose_name='Usuario',
    )
    usuario_username = models.CharField(
        'Usuario (snapshot)', max_length=150, blank=True,
        help_text='Nombre de usuario en el momento del intento, para que el historial sobreviva si el usuario se elimina.',
    )
    empresa = models.ForeignKey(
        'tenants.Empresa', on_delete=models.SET_NULL,
        null=True, blank=True, related_name='security_logs',
        verbose_name='Empresa',
    )
    modulo = models.ForeignKey(
        ModuloProtegido, on_delete=models.SET_NULL,
        null=True, blank=True, related_name='logs', verbose_name='Módulo',
    )
    modulo_codigo = models.CharField('Módulo (snapshot)', max_length=50, blank=True)
    fecha_hora = models.DateTimeField('Fecha y hora', auto_now_add=True)
    ip = models.GenericIPAddressField('IP', null=True, blank=True)
    navegador = models.CharField('Navegador', max_length=255, blank=True)
    resultado = models.CharField('Resultado', max_length=20, choices=Resultado.choices)
    codigo_correcto = models.BooleanField('Código correcto', null=True, blank=True)
    expirado = models.BooleanField('Expirado', default=False)

    class Meta:
        verbose_name = 'Registro de auditoría'
        verbose_name_plural = 'Auditoría de accesos'
        ordering = ['-fecha_hora']

    def __str__(self):
        return f'{self.usuario_username} · {self.modulo_codigo} · {self.get_resultado_display()}'


class PrivilegioRol(models.Model):
    """Cambio hecho por el Dueño a un privilegio de un rol, en una empresa.

    Solo se guardan las diferencias frente al valor por defecto (ver
    `security/privilegios.py`); si el Dueño vuelve al valor por defecto, la
    fila se elimina. Los privilegios del Dueño y del Superadministrador no
    son configurables y nunca se guardan aquí.
    """

    empresa = models.ForeignKey(
        'tenants.Empresa', on_delete=models.CASCADE, related_name='privilegios_rol',
    )
    rol = models.CharField('Rol', max_length=20)
    codigo = models.CharField('Privilegio', max_length=60)
    permitido = models.BooleanField('Permitido', default=False)
    actualizado = models.DateTimeField(auto_now=True)
    actualizado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
        related_name='+',
    )

    class Meta:
        verbose_name = 'Privilegio de rol'
        verbose_name_plural = 'Privilegios de rol'
        constraints = [
            models.UniqueConstraint(fields=['empresa', 'rol', 'codigo'], name='uniq_privilegio_empresa_rol_codigo'),
        ]

    def __str__(self):
        return f'{self.empresa_id}:{self.rol}:{self.codigo}={self.permitido}'

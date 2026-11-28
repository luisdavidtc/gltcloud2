"""
Lógica de negocio de `security`: generar y enviar el código de 6
dígitos, validarlo y registrar cada intento en la auditoría.

Vive separada de `views.py` a propósito (mismo criterio que
`purchases.services` o `inventory.services`): las vistas solo
traducen HTTP <-> estas funciones, para poder reutilizarlas más
adelante desde otro lugar (por ejemplo un comando de management o una
API) sin duplicar la lógica.

Nota sobre el envío de correo (corrección post-entrega, ver
CAMBIOS_OTP_EMAIL.md): la versión original llamaba `send_mail(...,
fail_silently=True)`. Con `fail_silently=True`, Django atrapa
CUALQUIER excepción del socket SMTP (host caído, puerto cerrado,
usuario/clave inválidos, TLS mal configurado, remitente rechazado,
etc.) y no la vuelve a lanzar — la función simplemente no hace nada,
sin ninguna señal de error. Eso combinado con que la vista nunca
comprobaba si el envío había funcionado de verdad, producía
exactamente el síntoma reportado: el modal decía "Código enviado" y
se guardaba un log 'codigo_enviado', pero el correo real nunca salía
del servidor si el SMTP estaba mal configurado (o no configurado, ver
`erp_config/settings.py`, que en ese caso ni siquiera intenta SMTP:
usa el backend de consola).

Ahora `_enviar_correo_codigo` usa `fail_silently=False`: cualquier
falla real de envío levanta una excepción concreta
(`smtplib.SMTPException`, `ConnectionRefusedError`, `socket.gaierror`,
`TimeoutError`, etc., según cuál sea el problema real de la red o las
credenciales). `generar_y_enviar_codigo` la captura, la registra
completa en el logger de Python (para que quede en los logs del
servidor con el traceback real) y en `SecurityAccessLog` (resultado
`ENVIO_FALLIDO`), y la vuelve a lanzar como `EnvioCodigoError` — una
excepción propia y explícita — para que `views.enviar_codigo` la
traduzca en un `ok: False` real hacia el modal, en vez de un falso
"enviado".
"""

import logging
import random
import smtplib
import socket
from datetime import timedelta

from django.contrib.auth.hashers import check_password, make_password
from django.core.mail import send_mail
from django.template.loader import render_to_string
from django.utils import timezone
from django.utils.html import strip_tags

from .models import ModuloProtegido, SecurityAccessLog, SecurityAuthorization, SecurityToken
from .tenant_utils import obtener_empresa_actual

logger = logging.getLogger('security.otp_email')

MINUTOS_EXPIRACION_TOKEN = 5
MINUTOS_VIGENCIA_AUTORIZACION = 30
MAX_INTENTOS_CODIGO = 5

# Interruptor general del "Acceso protegido" (código de verificación por
# correo para entrar a módulos como Contabilidad). Está DESACTIVADO a
# propósito: mientras sea False, ningún módulo pide código aunque en
# Seguridad > Configuración figure "Requiere token". Todo el flujo
# (modelos, correo, pantalla del código, historial) se conserva intacto:
# para volver a exigirlo basta con poner este valor en True.
VERIFICACION_POR_TOKEN_ACTIVA = False

# Errores esperables de un envío de correo real que fallan (SMTP caído,
# credenciales inválidas, timeout, DNS, conexión rechazada...). No se
# atrapa Exception a secas para no esconder errores de programación
# ajenos al envío (esos sí deben reventar el request como cualquier bug).
ERRORES_ENVIO_CORREO = (smtplib.SMTPException, socket.error, TimeoutError, OSError)


class EnvioCodigoError(Exception):
    """El código se generó pero el correo no pudo enviarse de verdad.
    `str(self)` trae el mensaje pensado para mostrarle al usuario (sin
    detalles técnicos); el error real siempre queda en el logger del
    servidor (`security.otp_email`) y en `SecurityAccessLog`."""


def obtener_modulo_protegido(codigo):
    """`ModuloProtegido` para `codigo`, o `None` si no está en el
    catálogo (en cuyo caso el módulo se trata como no protegido)."""
    return ModuloProtegido.objects.filter(codigo=codigo).first()


def usuario_exento_de_token(usuario):
    """Contador y Superadministrador de la plataforma nunca necesitan
    código, sin importar la configuración del módulo (regla explícita
    de roles del requerimiento: Administrador sí lo pide; Contador y
    Super Administrador, no)."""
    if usuario.es_superadmin_plataforma:
        return True
    if usuario.role == usuario.Roles.CONTADOR:
        return True
    return False


def requiere_verificacion(request, modulo):
    """`True` si a este usuario, para este módulo, le corresponde pasar
    por el flujo de código (el módulo lo exige, el usuario no está
    exento por rol, y no tiene ya una autorización vigente)."""
    if not VERIFICACION_POR_TOKEN_ACTIVA:
        return False
    if modulo is None or not modulo.requiere_token:
        return False
    if usuario_exento_de_token(request.user):
        return False
    if tiene_autorizacion_vigente(request.user, modulo):
        return False
    return True


def tiene_autorizacion_vigente(usuario, modulo):
    return SecurityAuthorization.objects.filter(
        usuario=usuario, modulo=modulo, expira_en__gt=timezone.now(),
    ).exists()


def _ip_cliente(request):
    xff = request.META.get('HTTP_X_FORWARDED_FOR')
    if xff:
        return xff.split(',')[0].strip()
    return request.META.get('REMOTE_ADDR')


def _registrar_log(request, modulo, resultado, codigo_correcto=None, expirado=False):
    usuario = request.user if request.user.is_authenticated else None
    SecurityAccessLog.objects.create(
        usuario=usuario,
        usuario_username=getattr(usuario, 'username', ''),
        empresa=obtener_empresa_actual(request),
        modulo=modulo,
        modulo_codigo=modulo.codigo if modulo else '',
        ip=_ip_cliente(request),
        navegador=request.META.get('HTTP_USER_AGENT', '')[:255],
        resultado=resultado,
        codigo_correcto=codigo_correcto,
        expirado=expirado,
    )


def enmascarar_correo(correo):
    """`ana@empresa.com` -> `an***@empresa.com`, para mostrar en el
    modal a quién se le envió el código sin exponerlo completo."""
    if not correo or '@' not in correo:
        return correo or '(sin correo registrado)'
    usuario, dominio = correo.split('@', 1)
    visible = usuario[:2]
    return f'{visible}{"*" * max(len(usuario) - 2, 3)}@{dominio}'


def generar_y_enviar_codigo(request, modulo):
    """Genera un código de 6 dígitos, lo guarda cifrado (hash
    irreversible, nunca en texto plano), lo asocia al usuario y lo
    envía por correo. Devuelve el `SecurityToken` creado.

    Si el envío del correo falla de verdad (SMTP mal configurado,
    caído, credenciales inválidas, etc.), el token NO se deja
    vigente — se marca `usado` de una vez para que no quede un código
    "fantasma" que nadie recibió pero que técnicamente sigue siendo
    válido — y se levanta `EnvioCodigoError` con el mensaje para el
    usuario. El error real queda en el logger del servidor y en
    `SecurityAccessLog` (resultado `ENVIO_FALLIDO`)."""
    usuario = request.user
    codigo = f'{random.randint(0, 999999):06d}'
    ahora = timezone.now()

    token = SecurityToken.objects.create(
        usuario=usuario,
        empresa=obtener_empresa_actual(request),
        modulo=modulo,
        codigo_hash=make_password(codigo),
        expira_en=ahora + timedelta(minutes=MINUTOS_EXPIRACION_TOKEN),
        ip_solicitud=_ip_cliente(request),
    )

    try:
        _enviar_correo_codigo(usuario, codigo, modulo)
    except ERRORES_ENVIO_CORREO as error:
        token.usado = True
        token.save(update_fields=['usado'])
        logger.exception(
            'Fallo real al enviar el OTP por correo (usuario=%s, módulo=%s, '
            'EMAIL_BACKEND=%s, EMAIL_HOST=%s, EMAIL_PORT=%s): %s',
            usuario.username, modulo.codigo,
            _backend_actual(), _host_actual(), _port_actual(), error,
        )
        _registrar_log(request, modulo, resultado=SecurityAccessLog.Resultado.ENVIO_FALLIDO)
        raise EnvioCodigoError(
            'No se pudo enviar el código a tu correo. Contacta al '
            'administrador para revisar la configuración de correo saliente.'
        ) from error
    except ValueError as error:
        # `usuario.email` vacío u otro dato faltante: ver _enviar_correo_codigo.
        token.usado = True
        token.save(update_fields=['usado'])
        logger.error(
            'No se envió el OTP (usuario=%s, módulo=%s): %s',
            usuario.username, modulo.codigo, error,
        )
        _registrar_log(request, modulo, resultado=SecurityAccessLog.Resultado.ENVIO_FALLIDO)
        raise EnvioCodigoError(str(error)) from error

    _registrar_log(request, modulo, resultado=SecurityAccessLog.Resultado.CODIGO_ENVIADO)
    return token


def _backend_actual():
    from django.conf import settings
    return settings.EMAIL_BACKEND


def _host_actual():
    from django.conf import settings
    return settings.EMAIL_HOST or '(vacío — por eso usa el backend de consola, no SMTP real)'


def _port_actual():
    from django.conf import settings
    return settings.EMAIL_PORT


def _enviar_correo_codigo(usuario, codigo, modulo):
    if not usuario.email:
        # Antes: `return` silencioso — el flujo seguía como si el
        # correo se hubiera enviado. Ahora es un fallo explícito.
        raise ValueError(
            f'El usuario "{usuario.username}" no tiene correo registrado; '
            'no hay a dónde enviar el código.'
        )

    contexto = {
        'usuario': usuario,
        'codigo': codigo,
        'modulo': modulo,
        'minutos': MINUTOS_EXPIRACION_TOKEN,
    }
    html = render_to_string('security/email_codigo.html', contexto)
    texto_plano = strip_tags(html)
    send_mail(
        subject='Código de acceso GLT Cloud',
        message=texto_plano,
        from_email=None,  # usa DEFAULT_FROM_EMAIL
        recipient_list=[usuario.email],
        html_message=html,
        fail_silently=False,
    )


def validar_codigo(request, modulo, codigo_ingresado):
    """Valida el código ingresado contra el último token pendiente del
    usuario para este módulo. Devuelve `(ok, mensaje)`; si `ok` es
    `True` ya quedó creada la `SecurityAuthorization` de 30 minutos."""
    usuario = request.user
    ahora = timezone.now()

    token = (
        SecurityToken.objects.filter(usuario=usuario, modulo=modulo, usado=False)
        .order_by('-creado_en')
        .first()
    )
    if token is None:
        _registrar_log(
            request, modulo, resultado=SecurityAccessLog.Resultado.CODIGO_INCORRECTO,
            codigo_correcto=False,
        )
        return False, 'No hay un código pendiente para este módulo. Solicita uno nuevo.'

    if ahora >= token.expira_en:
        _registrar_log(
            request, modulo, resultado=SecurityAccessLog.Resultado.EXPIRADO,
            codigo_correcto=False, expirado=True,
        )
        return False, 'El código expiró. Solicita uno nuevo.'

    if token.intentos_fallidos >= MAX_INTENTOS_CODIGO:
        _registrar_log(
            request, modulo, resultado=SecurityAccessLog.Resultado.BLOQUEADO,
            codigo_correcto=False,
        )
        return False, 'Demasiados intentos fallidos con este código. Solicita uno nuevo.'

    if not check_password(codigo_ingresado, token.codigo_hash):
        token.intentos_fallidos += 1
        token.save(update_fields=['intentos_fallidos'])
        _registrar_log(
            request, modulo, resultado=SecurityAccessLog.Resultado.CODIGO_INCORRECTO,
            codigo_correcto=False,
        )
        return False, 'Código incorrecto.'

    token.usado = True
    token.usado_en = ahora
    token.save(update_fields=['usado', 'usado_en'])

    SecurityAuthorization.objects.create(
        usuario=usuario,
        empresa=obtener_empresa_actual(request),
        modulo=modulo,
        expira_en=ahora + timedelta(minutes=MINUTOS_VIGENCIA_AUTORIZACION),
        ip_autorizacion=_ip_cliente(request),
    )
    _registrar_log(
        request, modulo, resultado=SecurityAccessLog.Resultado.VALIDADO,
        codigo_correcto=True,
    )
    return True, 'Código validado correctamente.'

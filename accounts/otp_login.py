"""
Lógica de negocio del login por correo + OTP (reemplaza el login por
NIT + usuario + contraseña). Mismo criterio del resto del proyecto
(ver `security/services.py`): las vistas (`accounts/views.py`) solo
traducen HTTP <-> estas funciones.

Cubre:
- Resolver el usuario a partir del correo (sin revelar si existe).
- Generar, enviar y validar el código OTP de 6 dígitos.
- Límite de solicitudes (evita abuso de reenvío) y de intentos.
- Dispositivos confiables: crear, reconocer, revocar.

Todo el registro de auditoría queda en `LoginAccessLog`
(`accounts.models`).
"""

import logging
import random
import secrets
import smtplib
import socket
import unicodedata
from datetime import timedelta

from django.contrib.auth.hashers import check_password, make_password
from django.core.mail import send_mail
from django.template.loader import render_to_string
from django.utils import timezone
from django.utils.html import strip_tags

from .models import CustomUser, LoginAccessLog, LoginOTP, TrustedDevice

logger = logging.getLogger('accounts.otp_login')

MINUTOS_EXPIRACION_OTP = 10
MAX_INTENTOS_CODIGO = 5
MAX_SOLICITUDES_POR_HORA = 5
SEGUNDOS_ENTRE_REENVIOS = 45
DIAS_VIGENCIA_DISPOSITIVO = 30

COOKIE_DISPOSITIVO = 'glt_dispositivo_confiable'

ERRORES_ENVIO_CORREO = (smtplib.SMTPException, socket.error, TimeoutError, OSError)


class EnvioCodigoError(Exception):
    """El código se generó pero el correo no pudo enviarse de verdad.
    `str(self)` trae el mensaje para mostrarle al usuario; el detalle
    técnico siempre queda en el logger del servidor."""


class SolicitudLimitadaError(Exception):
    """Se pidieron demasiados códigos en poco tiempo para el mismo
    correo (reenvío inmediato o abuso). `str(self)` trae el mensaje
    para el usuario."""


# ===================== Resolución de usuario por correo =====================

def resolver_usuario_por_email(email):
    """Usuario activo cuyo correo coincide EXACTAMENTE (sin distinguir
    mayúsculas) con `email` — o `None` si no hay ninguno o hay más de
    uno (nunca se elige uno al azar). Mismo criterio que
    `accounts.views._resolver_empresa_login` para NIT/correo de
    empresa: 0 o más de 1 coincidencia se trata igual, como "no
    encontrado", para no tener que distinguir el motivo hacia afuera."""
    email = (email or '').strip().lower()
    if not email:
        return None
    candidatos = CustomUser.objects.filter(email__iexact=email, is_active=True)
    if candidatos.count() == 1:
        return candidatos.first()
    return None


def resolver_usuario_por_identificador(identificador):
    """Usuario activo al que corresponde lo que se escribió en el campo
    "Usuario o correo electrónico", o `None`.

    - Si trae `@`, se prueba primero como correo (mismo criterio de
      `resolver_usuario_por_email`: 0 o más de 1 coincidencia = no
      encontrado). El correo tiene prioridad, así nadie puede "robarle"
      el correo a otro poniéndolo como nombre de usuario.
    - Si no resolvió como correo (o no trae `@`), se prueba como nombre
      de usuario: primero coincidencia exacta y, si no hay, sin
      distinguir mayúsculas siempre que sea una única coincidencia
      (teclados móviles que capitalizan la primera letra).

    Solo resuelve a quién corresponde; la contraseña se valida después
    con `authenticate()`, igual que antes."""
    ident = (identificador or '').strip()
    if not ident:
        return None
    if '@' in ident:
        por_correo = resolver_usuario_por_email(ident)
        if por_correo is not None:
            return por_correo
    ident = unicodedata.normalize('NFKC', ident)
    activos = CustomUser.objects.filter(is_active=True)
    exacto = activos.filter(username=ident).first()
    if exacto is not None:
        return exacto
    candidatos = list(activos.filter(username__iexact=ident)[:2])
    return candidatos[0] if len(candidatos) == 1 else None


# ===================== Utilidades comunes =====================

def _ip_cliente(request):
    xff = request.META.get('HTTP_X_FORWARDED_FOR')
    if xff:
        return xff.split(',')[0].strip()
    return request.META.get('REMOTE_ADDR')


def registrar_evento(request, evento, usuario=None, email_intentado=''):
    LoginAccessLog.objects.create(
        usuario=usuario,
        email_intentado=email_intentado or getattr(usuario, 'email', ''),
        evento=evento,
        ip=_ip_cliente(request),
        navegador=request.META.get('HTTP_USER_AGENT', '')[:255],
    )


def enmascarar_correo(correo):
    """`ana@empresa.com` -> `an***@empresa.com`."""
    if not correo or '@' not in correo:
        return correo or '(correo no disponible)'
    usuario, dominio = correo.split('@', 1)
    visible = usuario[:2]
    return f'{visible}{"*" * max(len(usuario) - 2, 3)}@{dominio}'


# ===================== Generar y enviar el código =====================

def _puede_solicitar_codigo(usuario):
    """`True` si `usuario` todavía no superó el límite de solicitudes
    (evita que alguien sature el correo del usuario pidiendo códigos
    en bucle): máximo `MAX_SOLICITUDES_POR_HORA` códigos generados en
    la última hora, y un mínimo de `SEGUNDOS_ENTRE_REENVIOS` desde el
    último envío."""
    ahora = timezone.now()
    ultimo = usuario.login_otps.order_by('-creado_en').first()
    if ultimo is not None and (ahora - ultimo.creado_en).total_seconds() < SEGUNDOS_ENTRE_REENVIOS:
        return False
    recientes = usuario.login_otps.filter(creado_en__gte=ahora - timedelta(hours=1)).count()
    return recientes < MAX_SOLICITUDES_POR_HORA


def generar_y_enviar_codigo(request, usuario):
    """Genera un OTP de 6 dígitos, lo guarda cifrado y lo envía al
    correo del usuario. Lanza `SolicitudLimitadaError` si se superó el
    límite de solicitudes, o `EnvioCodigoError` si el correo no pudo
    enviarse de verdad (en ese caso el token queda invalidado, nunca
    "fantasma"). Devuelve el `LoginOTP` creado."""
    if not _puede_solicitar_codigo(usuario):
        registrar_evento(request, 'solicitud_limitada', usuario=usuario)
        raise SolicitudLimitadaError(
            'Ya enviamos un código hace poco. Espera un momento antes de pedir uno nuevo.'
        )

    codigo = f'{random.randint(0, 999999):06d}'
    ahora = timezone.now()

    token = LoginOTP.objects.create(
        usuario=usuario,
        email=usuario.email,
        codigo_hash=make_password(codigo),
        expira_en=ahora + timedelta(minutes=MINUTOS_EXPIRACION_OTP),
        ip_solicitud=_ip_cliente(request),
    )

    try:
        _enviar_correo_codigo(usuario, codigo)
    except ERRORES_ENVIO_CORREO as error:
        token.usado = True
        token.save(update_fields=['usado'])
        logger.exception(
            'Fallo real al enviar el OTP de login (usuario=%s): %s', usuario.username, error,
        )
        registrar_evento(request, 'envio_fallido', usuario=usuario)
        raise EnvioCodigoError(
            'No se pudo enviar el código a tu correo. Contacta al administrador '
            'para revisar la configuración de correo saliente.'
        ) from error

    registrar_evento(request, 'codigo_enviado', usuario=usuario)
    return token


def _enviar_correo_codigo(usuario, codigo):
    contexto = {'usuario': usuario, 'codigo': codigo, 'minutos': MINUTOS_EXPIRACION_OTP}
    html = render_to_string('accounts/email_otp_login.html', contexto)
    texto_plano = strip_tags(html)
    send_mail(
        subject='Tu código de acceso — GLT Cloud',
        message=texto_plano,
        from_email=None,  # usa DEFAULT_FROM_EMAIL
        recipient_list=[usuario.email],
        html_message=html,
        fail_silently=False,
    )


# ===================== Validar el código =====================

def validar_codigo(request, usuario, codigo_ingresado):
    """Valida `codigo_ingresado` contra el último OTP pendiente de
    `usuario`. Devuelve `(ok, mensaje)`; nunca lanza excepción por
    código incorrecto/expirado/bloqueado (son resultados normales del
    flujo, no errores de programación)."""
    ahora = timezone.now()
    token = usuario.login_otps.filter(usado=False).order_by('-creado_en').first()

    if token is None:
        registrar_evento(request, 'codigo_incorrecto', usuario=usuario)
        return False, 'Código incorrecto o expirado.'

    if ahora >= token.expira_en:
        registrar_evento(request, 'expirado', usuario=usuario)
        return False, 'El código expiró. Solicita uno nuevo.'

    if token.intentos_fallidos >= MAX_INTENTOS_CODIGO:
        registrar_evento(request, 'bloqueado', usuario=usuario)
        return False, 'Demasiados intentos fallidos con este código. Solicita uno nuevo.'

    if not check_password(codigo_ingresado, token.codigo_hash):
        token.intentos_fallidos += 1
        token.save(update_fields=['intentos_fallidos'])
        registrar_evento(request, 'codigo_incorrecto', usuario=usuario)
        return False, 'Código incorrecto.'

    token.usado = True
    token.usado_en = ahora
    token.save(update_fields=['usado', 'usado_en'])
    registrar_evento(request, 'validado', usuario=usuario)
    return True, 'Código validado correctamente.'


# ===================== Dispositivos confiables =====================

def _resumen_navegador(request):
    ua = request.META.get('HTTP_USER_AGENT', '')
    return ua[:255]


def crear_dispositivo_confiable(request, usuario):
    """Crea un `TrustedDevice` para `usuario` y devuelve
    `(dispositivo, valor_cookie)`. `valor_cookie` (`selector:secreto`)
    es lo único que debe guardarse en la cookie del navegador — el
    secreto en texto plano NUNCA se guarda en base de datos, solo su
    hash (ver `TrustedDevice`)."""
    selector = secrets.token_hex(16)
    secreto = secrets.token_urlsafe(32)
    dispositivo = TrustedDevice.objects.create(
        usuario=usuario,
        selector=selector,
        validador_hash=make_password(secreto),
        nombre_dispositivo=_resumen_navegador(request),
        ip_creacion=_ip_cliente(request),
        expira_en=timezone.now() + timedelta(days=DIAS_VIGENCIA_DISPOSITIVO),
    )
    registrar_evento(request, 'dispositivo_confiado', usuario=usuario)
    return dispositivo, f'{selector}:{secreto}'


def reconocer_dispositivo(request, usuario):
    """`True` si la cookie de dispositivo confiable del request
    corresponde a un `TrustedDevice` vigente de `usuario` — nunca de
    otro usuario, aunque la cookie sea válida: el correo ingresado
    manda. Actualiza `ultimo_uso` cuando reconoce el dispositivo."""
    valor = request.COOKIES.get(COOKIE_DISPOSITIVO)
    if not valor or ':' not in valor:
        return False
    selector, _, secreto = valor.partition(':')
    dispositivo = TrustedDevice.objects.filter(
        selector=selector, usuario=usuario,
    ).first()
    if dispositivo is None or not dispositivo.esta_vigente():
        return False
    if not check_password(secreto, dispositivo.validador_hash):
        return False

    dispositivo.ultimo_uso = timezone.now()
    dispositivo.save(update_fields=['ultimo_uso'])
    registrar_evento(request, 'dispositivo_reconocido', usuario=usuario)
    return True


def establecer_cookie_dispositivo(response, request, valor_cookie):
    response.set_cookie(
        COOKIE_DISPOSITIVO,
        valor_cookie,
        max_age=DIAS_VIGENCIA_DISPOSITIVO * 24 * 60 * 60,
        httponly=True,
        secure=request.is_secure(),
        samesite='Lax',
    )


def borrar_cookie_dispositivo(response):
    response.delete_cookie(COOKIE_DISPOSITIVO)


def revocar_dispositivo(request, usuario, dispositivo_id):
    """Revoca un `TrustedDevice` puntual de `usuario` (nunca de otro
    usuario: siempre filtrado por `usuario=usuario`)."""
    actualizados = TrustedDevice.objects.filter(
        pk=dispositivo_id, usuario=usuario, revocado=False,
    ).update(revocado=True, revocado_en=timezone.now())
    if actualizados:
        registrar_evento(request, 'dispositivo_revocado', usuario=usuario)
    return bool(actualizados)


def revocar_todos_los_dispositivos(request, usuario):
    """Invalida todos los dispositivos confiables de `usuario` (por
    ejemplo, al cambiar la contraseña u otro dato crítico de
    seguridad)."""
    actualizados = TrustedDevice.objects.filter(usuario=usuario, revocado=False).update(
        revocado=True, revocado_en=timezone.now(),
    )
    if actualizados:
        registrar_evento(request, 'dispositivo_revocado', usuario=usuario)
    return actualizados

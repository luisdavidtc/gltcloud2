"""
Lógica de dominio del segundo factor (2FA) por TOTP — RFC 6238.

Vive separada de `views_totp.py` a propósito (mismo criterio que
`security/services.py` o `purchases/services.py`): las vistas solo
traducen HTTP <-> estas funciones.

Tres responsabilidades:

1. Cifrado simétrico del secreto TOTP (`_fernet`, `cifrar_secreto`,
   `descifrar_secreto`). El secreto TOTP, a diferencia de una
   contraseña o de un código de un solo uso, **debe poder leerse de
   vuelta** — el servidor necesita el valor real para recalcular el
   código de 6 dígitos y compararlo en cada inicio de sesión. Por eso
   no se puede aplicar un hash irreversible (como sí se hace con
   `SecurityToken.codigo_hash` en la app `security`, o con las
   contraseñas de usuario): se usa cifrado simétrico reversible
   (Fernet, de la librería `cryptography` — AES-128-CBC + HMAC,
   autenticado). La clave de cifrado sale de
   `settings.TOTP_ENCRYPTION_KEY`.

2. Generación y verificación de códigos TOTP con `pyotp` (librería
   estándar, RFC 6238; no se implementa el algoritmo a mano). Ventana
   de tolerancia ±30 segundos = `valid_window=1` en pyotp (1 paso de
   30s a cada lado del paso actual).

3. Códigos de recuperación: se generan 10, se muestran una sola vez en
   texto plano (la vista los guarda solo en la sesión, nunca en la
   base de datos) y se guardan cifrados con el mismo hash irreversible
   que usa Django para contraseñas (`make_password` /
   `check_password`) — igual que `SecurityToken.codigo_hash` en
   `security/models.py` — porque un código de recuperación es de un
   solo uso y solo hace falta compararlo, nunca volver a mostrarlo.
"""

import base64
import hashlib
import secrets
from datetime import timedelta

import pyotp
from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings
from django.contrib.auth.hashers import check_password, make_password
from django.utils import timezone

MAX_INTENTOS_TOTP = 5
MINUTOS_BLOQUEO_TOTP = 15
NOMBRE_EMISOR = 'GLT Cloud ERP'
CANTIDAD_CODIGOS_RECUPERACION = 10


def _fernet():
    """Instancia de Fernet a partir de `settings.TOTP_ENCRYPTION_KEY`.

    Esa variable ya debe traer una clave Fernet válida (44 caracteres,
    urlsafe-base64) — ver `erp_config/settings.py`, donde se deriva
    automáticamente de `SECRET_KEY` si no se definió
    `TOTP_ENCRYPTION_KEY` en el `.env` (solo para no romper instalaciones
    existentes; en producción se recomienda definir una propia)."""
    return Fernet(settings.TOTP_ENCRYPTION_KEY)


def cifrar_secreto(secreto_plano):
    """Cifra el secreto TOTP (texto plano, base32) para guardarlo en
    `CustomUser.two_factor_secret`."""
    return _fernet().encrypt(secreto_plano.encode('utf-8')).decode('utf-8')


def descifrar_secreto(secreto_cifrado):
    """Descifra `CustomUser.two_factor_secret`. Devuelve `None` si el
    valor está vacío o corrupto (clave de cifrado distinta, dato
    truncado, etc.) en vez de reventar el login."""
    if not secreto_cifrado:
        return None
    try:
        return _fernet().decrypt(secreto_cifrado.encode('utf-8')).decode('utf-8')
    except (InvalidToken, ValueError):
        return None


def generar_secreto():
    """Nuevo secreto TOTP aleatorio (base32, compatible con Google
    Authenticator, Microsoft Authenticator, Authy, 2FAS y Aegis, todas
    lectoras estándar de RFC 6238)."""
    return pyotp.random_base32()


def uri_aprovisionamiento(usuario, secreto_plano):
    """URI `otpauth://` que codifica el código QR. Los lectores
    compatibles con RFC 6238 (Google/Microsoft Authenticator, Authy,
    2FAS, Aegis) leen este mismo formato estándar."""
    etiqueta = usuario.email or usuario.username
    return pyotp.totp.TOTP(secreto_plano).provisioning_uri(
        name=etiqueta, issuer_name=NOMBRE_EMISOR,
    )


def verificar_codigo_totp(secreto_plano, codigo_ingresado):
    """`True` si `codigo_ingresado` (6 dígitos) es válido para
    `secreto_plano` dentro de la ventana de tolerancia de ±30
    segundos (`valid_window=1`)."""
    if not secreto_plano or not codigo_ingresado:
        return False
    codigo_ingresado = codigo_ingresado.strip().replace(' ', '')
    if not (codigo_ingresado.isdigit() and len(codigo_ingresado) == 6):
        return False
    return pyotp.TOTP(secreto_plano).verify(codigo_ingresado, valid_window=1)


def usuario_bloqueado(usuario):
    """`True` si el usuario todavía está dentro de la ventana de
    bloqueo temporal por intentos fallidos de TOTP."""
    return bool(usuario.locked_until and timezone.now() < usuario.locked_until)


def registrar_intento_fallido(usuario):
    """Suma un intento fallido de TOTP; al llegar a
    `MAX_INTENTOS_TOTP` bloquea la cuenta `MINUTOS_BLOQUEO_TOTP`
    minutos (protección contra fuerza bruta) y reinicia el contador
    para que el bloqueo no se extienda en cascada."""
    usuario.failed_totp_attempts += 1
    if usuario.failed_totp_attempts >= MAX_INTENTOS_TOTP:
        usuario.locked_until = timezone.now() + timedelta(minutes=MINUTOS_BLOQUEO_TOTP)
        usuario.failed_totp_attempts = 0
    usuario.save(update_fields=['failed_totp_attempts', 'locked_until'])


def registrar_intento_exitoso(usuario):
    """Limpia contador de intentos fallidos y bloqueo, y marca la
    hora del último inicio de sesión validado por TOTP."""
    usuario.failed_totp_attempts = 0
    usuario.locked_until = None
    usuario.last_totp_login = timezone.now()
    usuario.save(update_fields=['failed_totp_attempts', 'locked_until', 'last_totp_login'])


# ===================== Códigos de recuperación =====================

def _generar_codigo_recuperacion():
    """Un código de recuperación individual, formato `XXXX-XXXX`
    (mayúsculas + dígitos, sin caracteres ambiguos como 0/O o 1/I)."""
    alfabeto = 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789'
    mitad = lambda: ''.join(secrets.choice(alfabeto) for _ in range(4))
    return f'{mitad()}-{mitad()}'


def generar_codigos_recuperacion():
    """10 códigos de recuperación únicos, en texto plano — para
    mostrarlos una sola vez en pantalla. Nunca se guardan así en la
    base de datos (ver `hashear_codigos_recuperacion`)."""
    codigos = set()
    while len(codigos) < CANTIDAD_CODIGOS_RECUPERACION:
        codigos.add(_generar_codigo_recuperacion())
    return list(codigos)


def hashear_codigos_recuperacion(codigos_planos):
    """Convierte la lista de códigos en texto plano en la estructura
    que se guarda en `CustomUser.two_factor_recovery_codes`: un hash
    irreversible por código (mismo hasher que usa Django para
    contraseñas) más su estado de uso."""
    return [
        {'hash': make_password(codigo), 'usado': False, 'usado_en': None}
        for codigo in codigos_planos
    ]


def _normalizar_codigo_recuperacion(codigo):
    return (codigo or '').strip().upper()


def verificar_codigo_recuperacion(usuario, codigo_ingresado):
    """Busca `codigo_ingresado` entre los códigos de recuperación no
    usados de `usuario`. Si coincide, lo marca como usado (de un solo
    uso) y guarda el cambio. Devuelve `True`/`False`."""
    codigo_ingresado = _normalizar_codigo_recuperacion(codigo_ingresado)
    if not codigo_ingresado:
        return False

    codigos = usuario.two_factor_recovery_codes or []
    for entrada in codigos:
        if entrada.get('usado'):
            continue
        if check_password(codigo_ingresado, entrada['hash']):
            entrada['usado'] = True
            entrada['usado_en'] = timezone.now().isoformat()
            usuario.two_factor_recovery_codes = codigos
            usuario.save(update_fields=['two_factor_recovery_codes'])
            return True
    return False


def contar_codigos_recuperacion_disponibles(usuario):
    codigos = usuario.two_factor_recovery_codes or []
    return sum(1 for entrada in codigos if not entrada.get('usado'))


def derivar_clave_desde_secret_key(secret_key):
    """Deriva una clave Fernet válida (32 bytes urlsafe-base64) a
    partir de `SECRET_KEY`, solo como respaldo para no romper
    instalaciones que todavía no definieron `TOTP_ENCRYPTION_KEY` en su
    `.env` — ver `erp_config/settings.py`. En producción se recomienda
    definir `TOTP_ENCRYPTION_KEY` de forma independiente de
    `SECRET_KEY` (buena práctica: no reutilizar la misma clave para
    dos propósitos distintos)."""
    digest = hashlib.sha256(secret_key.encode('utf-8')).digest()
    return base64.urlsafe_b64encode(digest).decode('utf-8')

"""
Cifrado de secretos de la tienda (llaves de la pasarela de pago).

Las llaves que permiten cobrar y validar eventos NO se guardan en texto plano:
se cifran con Fernet (AES-128-CBC + HMAC) antes de ir a la base de datos y solo
se descifran en el servidor al momento de usarlas. Nunca se vuelven a mostrar.

Clave de cifrado, en orden de preferencia:
1. `settings.PAGOS_ENCRYPTION_KEY` o la variable de entorno `PAGOS_ENCRYPTION_KEY`
   (una clave Fernet válida: `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`).
2. Si no existe, se deriva de `SECRET_KEY`. Funciona, pero cambiar `SECRET_KEY`
   haría ilegibles las llaves guardadas (el sistema lo detecta y pide volver a
   ingresarlas); en producción define una clave propia.
"""

import base64
import hashlib
import os

from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings


def _fernet():
    clave = getattr(settings, 'PAGOS_ENCRYPTION_KEY', '') or os.getenv('PAGOS_ENCRYPTION_KEY', '')
    if clave:
        return Fernet(clave.encode() if isinstance(clave, str) else clave)
    derivada = base64.urlsafe_b64encode(hashlib.sha256(('glt-pagos:' + settings.SECRET_KEY).encode()).digest())
    return Fernet(derivada)


def cifrar(texto):
    return _fernet().encrypt(texto.encode('utf-8')).decode('utf-8') if texto else ''


def descifrar(token):
    """Texto plano, o `None` si está vacío, corrupto o cifrado con otra clave."""
    if not token:
        return None
    try:
        return _fernet().decrypt(token.encode('utf-8')).decode('utf-8')
    except (InvalidToken, ValueError):
        return None

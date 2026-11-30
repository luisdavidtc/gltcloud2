"""Credenciales de la integración de IA, aisladas por empresa."""

import base64
import hashlib
import os
from dataclasses import dataclass, field

from cryptography.fernet import Fernet, InvalidToken

from accounts.decorators import rol_efectivo

from .models import ConfiguracionIA

MENSAJE_SIN_LLAVE = 'Configura OPENAI_API_KEY para escanear facturas'


class CifradoNoDisponible(Exception):
    pass


@dataclass(frozen=True)
class CredencialOpenAI:
    llave: str = field(repr=False)
    fuente: str

    @property
    def huella(self):
        return hashlib.sha256(f'{modelo_facturas()}\0{self.llave}'.encode()).hexdigest()


def puede_configurar_ia(request):
    return bool(getattr(request, 'empresa', None) and rol_efectivo(request) == 'admin')


def configuracion_ia(empresa):
    return ConfiguracionIA.objects.filter(empresa=empresa).first() or ConfiguracionIA(empresa=empresa)


def cifrador():
    dedicada = os.getenv('OPENAI_SETTINGS_ENCRYPTION_KEY', '').strip()
    secreto = os.getenv('SECRET_KEY', '').strip()
    try:
        if dedicada:
            return Fernet(dedicada.encode())
        if secreto:
            derivada = hashlib.sha256(b'glt:openai-settings:v1:' + secreto.encode()).digest()
            return Fernet(base64.urlsafe_b64encode(derivada))
    except ValueError:
        pass
    raise CifradoNoDisponible('Configura OPENAI_SETTINGS_ENCRYPTION_KEY o SECRET_KEY en el servidor para cifrar la llave.')


def credencial_openai(config):
    if config.openai_api_key:
        try:
            llave = cifrador().decrypt(config.openai_api_key.encode()).decode()
        except (InvalidToken, UnicodeError):
            raise CifradoNoDisponible('No se pudo descifrar la llave guardada. Verifica la clave de cifrado del servidor.') from None
        return CredencialOpenAI(llave, 'base de datos')
    return CredencialOpenAI(os.getenv('OPENAI_API_KEY', '').strip(), 'entorno')


def modelo_facturas():
    return os.getenv('OPENAI_INVOICE_MODEL', '').strip() or 'gpt-4o'

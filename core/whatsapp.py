"""
Enlaces de WhatsApp (wa.me), sin usar la API oficial de WhatsApp
Business (decisión aprobada para esta fase). El enlace simplemente abre
WhatsApp (web o app) con el mensaje ya redactado; el envío final lo hace
el propio usuario con un clic.
"""

import re
from urllib.parse import quote


def generar_enlace_whatsapp(numero, mensaje=''):
    """Arma un enlace https://wa.me/<numero>?text=<mensaje>.

    - numero: teléfono en cualquier formato; se limpia dejando solo
      dígitos. Debe incluir el código de país (ej. 57 para Colombia)
      para que WhatsApp lo reconozca correctamente; esta función no lo
      agrega automáticamente.
    - mensaje: texto a precargar en el chat (se codifica para URL).

    Devuelve None si el número queda vacío tras la limpieza.
    """
    solo_digitos = re.sub(r'\D', '', numero or '')
    if not solo_digitos:
        return None
    return f'https://wa.me/{solo_digitos}?text={quote(mensaje)}'

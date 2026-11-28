"""Validación y normalización del trazo enviado desde la consulta pública."""

import base64
import binascii
from io import BytesIO

from PIL import Image


def normalizar_firma(valor):
    prefijo = 'data:image/png;base64,'
    error = 'Dibuja una firma válida antes de guardar.'
    if not valor.startswith(prefijo) or len(valor) > 120_000:
        raise ValueError(error)
    try:
        datos = base64.b64decode(valor[len(prefijo):], validate=True)
        with Image.open(BytesIO(datos), formats=['PNG']) as imagen:
            if not (1 <= imagen.width <= 1000 and 1 <= imagen.height <= 500) or imagen.n_frames != 1:
                raise ValueError(error)
            trazo = imagen.convert('RGBA')
        fondo = Image.new('RGBA', trazo.size, 'white')
        fondo.alpha_composite(trazo)
        resultado = fondo.convert('L')
        if resultado.getextrema()[0] >= 245:
            raise ValueError(error)
        archivo = BytesIO()
        resultado.save(archivo, format='PNG')
        return archivo.getvalue()
    except (OSError, SyntaxError, binascii.Error, Image.DecompressionBombError) as exc:
        raise ValueError(error) from exc

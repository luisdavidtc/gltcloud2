"""Envío HTTPS de cotizaciones mediante una cuenta Gmail autorizada."""

import base64
import json
import os
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from django.views.decorators.debug import sensitive_variables


VARIABLES_GMAIL = {
    'client_id': 'COTIZACIONES_GMAIL_CLIENT_ID',
    'client_secret': 'COTIZACIONES_GMAIL_CLIENT_SECRET',
    'refresh_token': 'COTIZACIONES_GMAIL_REFRESH_TOKEN',
}


def gmail_seleccionado():
    configurado = os.getenv('COTIZACIONES_CORREO_TRANSPORTE', '').strip().lower()
    return configurado == 'gmail_api' or any(os.getenv(nombre, '').strip() for nombre in VARIABLES_GMAIL.values())


MENSAJES_OAUTH = {
    'invalid_grant': 'Google rechazó el Refresh token. Comprueba que siga vigente y que se haya generado con el mismo cliente OAuth configurado en Vercel.',
    'invalid_client': 'Google rechazó el cliente OAuth. Revisa el Client ID y el Client Secret en Vercel Production.',
    'invalid_request': 'Google rechazó la solicitud. Revisa que los tres valores OAuth estén completos en Vercel Production.',
    'unauthorized_client': 'Google no autorizó este cliente OAuth. Revisa el cliente de tipo Aplicación web en Google Cloud.',
}


def _mensaje_error_oauth(error):
    try:
        with error:
            respuesta = json.loads(error.read(8192))
    except (OSError, ValueError, AttributeError):
        respuesta = None

    codigo = respuesta.get('error') if isinstance(respuesta, dict) else None
    if isinstance(codigo, str) and codigo in MENSAJES_OAUTH:
        return f'Gmail OAuth ({codigo}). {MENSAJES_OAUTH[codigo]}'
    return f'Google no pudo renovar la autorización de Gmail (HTTP {error.code}).'


class ErrorGmail(Exception):
    pass


@sensitive_variables()
def _json_post(url, cuerpo, cabeceras):
    solicitud = Request(url, data=cuerpo, headers=cabeceras, method='POST')
    with urlopen(solicitud, timeout=12) as respuesta:
        return json.loads(respuesta.read(65536))


@sensitive_variables()
def enviar_gmail(correo):
    credenciales = {campo: os.getenv(variable, '').strip() for campo, variable in VARIABLES_GMAIL.items()}
    faltantes = [variable for campo, variable in VARIABLES_GMAIL.items() if not credenciales[campo]]
    if faltantes:
        raise ErrorGmail('Faltan credenciales de Gmail API en Vercel Production: ' + ', '.join(faltantes) + '.')
    try:
        credenciales['grant_type'] = 'refresh_token'
        respuesta = _json_post(
            'https://oauth2.googleapis.com/token', urlencode(credenciales).encode(),
            {'Content-Type': 'application/x-www-form-urlencoded'},
        )
        token = respuesta['access_token']
    except HTTPError as error:
        raise ErrorGmail(_mensaje_error_oauth(error)) from None
    except (OSError, ValueError, KeyError, TypeError):
        raise ErrorGmail('No se pudo obtener una autorización de Gmail. Revisa la conexión y las credenciales.') from None

    try:
        bruto = base64.urlsafe_b64encode(correo.message().as_bytes()).decode('ascii')
        enviado = _json_post(
            'https://gmail.googleapis.com/gmail/v1/users/me/messages/send',
            json.dumps({'raw': bruto}).encode(),
            {'Authorization': f'Bearer {token}', 'Content-Type': 'application/json'},
        )
    except HTTPError as error:
        raise ErrorGmail(f'Gmail API rechazó el envío (HTTP {error.code}). Revisa el acceso gmail.send.') from None
    except (OSError, ValueError, TypeError):
        raise ErrorGmail('Gmail no confirmó el envío. Revisa Enviados antes de reintentar.') from None
    if not isinstance(enviado, dict) or not enviado.get('id'):
        raise ErrorGmail('Gmail no confirmó el envío. Revisa Enviados antes de reintentar.')
    return True

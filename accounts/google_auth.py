"""OpenID Connect sin persistir tokens ni crear cuentas sociales."""
import logging
from urllib.parse import urlsplit

from authlib.integrations.django_client import OAuth
from django.conf import settings
from django.urls import reverse


logger = logging.getLogger(__name__)


def disponible(request, *, diagnosticar=False):
    uri = settings.GOOGLE_REDIRECT_URI
    # La cookie que guarda state debe volver al mismo dominio.
    if not (settings.GOOGLE_CLIENT_ID and settings.GOOGLE_CLIENT_SECRET and uri):
        motivo = 'variables_incompletas'
    elif uri != request.build_absolute_uri(reverse('accounts:google_callback')):
        motivo = 'uri_distinta'
    elif request.is_secure() or (settings.DEBUG and urlsplit(uri).hostname in ('localhost', '127.0.0.1')):
        return True
    else:
        motivo = 'requiere_https'
    if diagnosticar:
        logger.warning('google_login motivo=%s https=%s', motivo, request.is_secure())
    return False


def cliente():
    return OAuth().register(
        'google',
        client_id=settings.GOOGLE_CLIENT_ID,
        client_secret=settings.GOOGLE_CLIENT_SECRET,
        server_metadata_url='https://accounts.google.com/.well-known/openid-configuration',
        client_kwargs={'scope': 'openid email profile', 'code_challenge_method': 'S256',
                       'token_endpoint_auth_method': 'client_secret_post', 'default_timeout': 10},
    )

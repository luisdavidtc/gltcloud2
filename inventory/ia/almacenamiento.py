"""Almacenamiento privado para imágenes de Inventario e Identidad."""

import re
from functools import wraps
from urllib.parse import urlsplit, urlunsplit

from django.conf import settings
from django.core.files.storage import FileSystemStorage, Storage
from django.utils.functional import cached_property


RUTA_R2 = re.compile(r'(?:productos/(?:ia-|r2-)|(?:empresa/(?:logos|favicon)|tienda/logos|tienda/disenos/[1-9][0-9]*|gastronomia/carta)/r2-)[0-9a-f]{32}\.[a-z0-9]{1,10}')


class ErrorAlmacenamientoIA(OSError):
    """Mensaje seguro para formularios con archivos."""


def _redirigir_a_r2(metodo):
    @wraps(metodo)
    def ejecutar(self, name, *args, **kwargs):
        if not RUTA_R2.fullmatch(str(name)):
            return metodo(self, name, *args, **kwargs)
        backend = self.r2
        from botocore.exceptions import BotoCoreError, ClientError
        try:
            return getattr(backend, metodo.__name__)(name, *args, **kwargs)
        except ClientError as error:
            codigo = error.response.get('Error', {}).get('Code')
            if codigo in ('403', 'AccessDenied', 'InvalidAccessKeyId', 'SignatureDoesNotMatch'):
                mensaje = 'R2 rechazó las credenciales o el permiso de escritura. Verifica las dos claves y el permiso Object Read & Write del bucket.'
            elif codigo in ('404', 'NoSuchBucket'):
                mensaje = 'R2 no encontró el bucket. Verifica PRODUCTO_IA_R2_BUCKET y que el endpoint sea de la misma cuenta.'
            else:
                mensaje = 'R2 rechazó la operación. Verifica los permisos y la configuración del bucket.'
            raise ErrorAlmacenamientoIA(mensaje) from None
        except BotoCoreError:
            raise ErrorAlmacenamientoIA('El ERP no pudo conectarse a R2. Verifica PRODUCTO_IA_R2_ENDPOINT.') from None
    return ejecutar


class AlmacenamientoProductoIA(FileSystemStorage):
    @cached_property
    def r2(self):
        configuracion = settings.PRODUCTO_IA_R2
        variables = {
            'endpoint_url': 'PRODUCTO_IA_R2_ENDPOINT',
            'bucket_name': 'PRODUCTO_IA_R2_BUCKET',
            'access_key': 'PRODUCTO_IA_R2_ACCESS_KEY_ID',
            'secret_key': 'PRODUCTO_IA_R2_SECRET_ACCESS_KEY',
        }
        faltantes = [variable for campo, variable in variables.items() if not configuracion.get(campo)]
        if faltantes:
            raise ErrorAlmacenamientoIA('Faltan variables en Vercel Production: ' + ', '.join(faltantes) + '.')
        try:
            endpoint = urlsplit(configuracion['endpoint_url'])
            ruta_valida = endpoint.path.rstrip('/') in ('', '/' + configuracion['bucket_name'])
            if endpoint.scheme != 'https' or not endpoint.hostname or endpoint.username or endpoint.query or endpoint.fragment or not ruta_valida:
                raise ValueError
        except ValueError:
            raise ErrorAlmacenamientoIA('PRODUCTO_IA_R2_ENDPOINT debe ser la URL HTTPS de S3 que muestra Cloudflare.') from None
        configuracion = {**configuracion, 'endpoint_url': urlunsplit(('https', endpoint.netloc, '', '', ''))}
        from storages.backends.s3 import S3Storage

        return S3Storage(
            **configuracion,
            region_name='auto',
            addressing_style='path',
            signature_version='s3v4',
            querystring_auth=True,
            querystring_expire=3600,
            default_acl=None,
            custom_domain=None,
            file_overwrite=True,
        )

    _open = _redirigir_a_r2(FileSystemStorage._open)
    _save = _redirigir_a_r2(FileSystemStorage._save)
    delete = _redirigir_a_r2(FileSystemStorage.delete)
    exists = _redirigir_a_r2(FileSystemStorage.exists)
    size = _redirigir_a_r2(FileSystemStorage.size)
    url = _redirigir_a_r2(FileSystemStorage.url)
    get_available_name = _redirigir_a_r2(Storage.get_available_name)

    def path(self, name):
        if RUTA_R2.fullmatch(str(name)):
            raise NotImplementedError('Las imágenes de R2 no tienen una ruta local.')
        return super().path(name)

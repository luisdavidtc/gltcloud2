"""Almacenamiento privado para imágenes del asistente de Inventario."""

import re
from functools import wraps

from django.conf import settings
from django.core.files.storage import FileSystemStorage, Storage
from django.utils.functional import cached_property


RUTA_R2 = re.compile(r'productos/ia-[0-9a-f]{32}\.[a-z0-9]{1,10}')


def _redirigir_a_r2(metodo):
    @wraps(metodo)
    def ejecutar(self, name, *args, **kwargs):
        if not RUTA_R2.fullmatch(str(name)):
            return metodo(self, name, *args, **kwargs)
        backend = self.r2
        from botocore.exceptions import BotoCoreError, ClientError
        try:
            return getattr(backend, metodo.__name__)(name, *args, **kwargs)
        except (BotoCoreError, ClientError):
            raise OSError('No se pudo acceder al almacenamiento R2 de productos.') from None
    return ejecutar


class AlmacenamientoProductoIA(FileSystemStorage):
    @cached_property
    def r2(self):
        configuracion = settings.PRODUCTO_IA_R2
        if not all(configuracion.values()):
            raise OSError('Completa las variables PRODUCTO_IA_R2 en el servidor.')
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

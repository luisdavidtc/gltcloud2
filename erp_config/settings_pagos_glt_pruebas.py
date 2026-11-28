"""Configuracion exclusiva para pruebas locales de Pagos GLT."""
from django.apps import AppConfig

from .settings import *

DATABASES = {'default': {'ENGINE': 'django.db.backends.sqlite3', 'NAME': ':memory:'}}
# La cadena historica del ERP requiere correcciones para arrancar desde cero.
# Estas pruebas crean las tablas a partir de los modelos en memoria.
MIGRATION_MODULES = {AppConfig.create(app).label: None for app in INSTALLED_APPS}
EMAIL_BACKEND = 'django.core.mail.backends.locmem.EmailBackend'

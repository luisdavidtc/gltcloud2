"""Usar exclusivamente para ejecutar pruebas en memoria."""
from django.apps import AppConfig

from .settings import *

DATABASES = {'default': {'ENGINE': 'django.db.backends.sqlite3', 'NAME': ':memory:'}}
MIGRATION_MODULES = {AppConfig.create(app).label: None for app in INSTALLED_APPS}
EMAIL_BACKEND = 'django.core.mail.backends.locmem.EmailBackend'
PASSWORD_HASHERS = ['django.contrib.auth.hashers.MD5PasswordHasher']

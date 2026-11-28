"""
URLs de la app core.

Una sola ruta parametrizada (`/modulo/<codigo>/`) sirve a todos los
ítems "🚧 Próximamente" del sidebar (ver `core/views.py`), para no
tener que declarar una URL por cada módulo futuro.
"""

from django.urls import path

from . import views

app_name = 'core'

urlpatterns = [
    path('<slug:codigo>/', views.modulo_en_desarrollo, name='en_desarrollo'),
]

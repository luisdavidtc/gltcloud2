"""
URLs de Gestión Municipal (montadas en /municipal/, ver erp_config/urls.py).

Cuando un submódulo tenga vista real, declarar su `path(...)` ANTES de la
ruta genérica `<modulo>/<seccion>/` para que tenga prioridad.
"""

from django.urls import path

from . import views

app_name = 'municipal'

urlpatterns = [
    path('', views.inicio, name='inicio'),
    path('<slug:modulo>/', views.modulo, name='modulo'),
    path('<slug:modulo>/<slug:seccion>/', views.seccion, name='seccion'),
]

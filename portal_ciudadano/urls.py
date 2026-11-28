"""
URLs del Portal Ciudadano, montadas en /portal/ (ver erp_config/urls.py).

Este archivo es autónomo a propósito: en el futuro puede usarse como
URLconf raíz de un host propio (portalciudadano.<dominio>) sin cambios.
Las páginas genéricas se generan desde `contenido.PAGINAS`.
"""

from django.urls import path

from . import views
from .contenido import PAGINAS

app_name = 'portal'

urlpatterns = [
    path('', views.inicio, name='inicio'),
    path('catastro/inmueble/<str:codigo>/', views.ficha_inmueble, name='ficha_inmueble'),
] + [
    path(p['ruta'], views.pagina, {'clave': clave}, name=clave)
    for clave, p in PAGINAS.items()
] + [
    # Va DESPUÉS de las rutas fijas (tramites/cita/, tramites/seguimiento/, ...)
    # para que el comodín <slug> no las capture.
    path('tramites/<slug:slug>/', views.tramite_detalle, name='tramite_detalle'),
]

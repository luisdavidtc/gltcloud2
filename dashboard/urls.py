"""
URLs de la app dashboard.
"""

from django.urls import path

from . import asistente, views

app_name = 'dashboard'

urlpatterns = [
    path('asistente-glt/', asistente.chat, name='asistente_glt'),
    path('', views.index, name='index'),
]

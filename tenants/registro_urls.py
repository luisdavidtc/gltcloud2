from django.urls import path

from . import registro_views

app_name = 'tenants_registro'

urlpatterns = [
    path('', registro_views.registro, name='inicio'),
    path('verificar/<str:token>/', registro_views.verificar, name='verificar'),
]

"""
URLs de `tenants`, montadas en `/licencia/` (ver erp_config/urls.py).
"""

from django.urls import path

from . import views

app_name = 'tenants'

urlpatterns = [
    path('vencida/', views.licencia_vencida, name='licencia_vencida'),
    path('suspendida/', views.empresa_suspendida, name='empresa_suspendida'),
    path('cambiar-empresa/', views.cambiar_empresa_activa, name='cambiar_empresa_activa'),
]

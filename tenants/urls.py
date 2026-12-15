"""
URLs de `tenants`, montadas en `/licencia/` (ver erp_config/urls.py).
"""

from django.urls import path

from . import saas_api, saas_pagos, saas_views, views

app_name = 'tenants'

urlpatterns = [
    path('mis-pagos/', saas_pagos.pagos, name='saas_pagos'),
    path('variables/', saas_views.variables, name='saas_variables'),
    path('integraciones/api/', saas_api.panel_api, name='saas_api'),
    path('api/v1/productos/', saas_api.productos, name='saas_api_productos'),
    path('api/v1/openapi.json', saas_api.esquema, name='saas_api_esquema'),
    path('exportaciones/catalogo.json', saas_api.exportar_catalogo, name='saas_exportar_catalogo'),
    path('exportaciones/catalogo.<slug:formato>', saas_api.exportar_catalogo, name='saas_exportar_formato'),
    path('exportaciones/', saas_views.exportaciones, name='saas_exportaciones'),
    path('mi-licencia/', saas_views.licencia, name='saas_licencia'),
    path('mi-plan/', saas_views.plan, name='saas_plan'),
    path('vencida/', views.licencia_vencida, name='licencia_vencida'),
    path('suspendida/', views.empresa_suspendida, name='empresa_suspendida'),
    path('cambiar-empresa/', views.cambiar_empresa_activa, name='cambiar_empresa_activa'),
]

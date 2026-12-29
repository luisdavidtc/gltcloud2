"""
URLs de `platform_admin`, montadas en `/superadmin/` (ver erp_config/urls.py).
"""

from django.urls import path

from dashboard import asistente

from tenants import saas_pagos, saas_views

from . import views, views_mensajes, views_programas

app_name = 'platform_admin'

urlpatterns = [
    path('empresas/<int:pk>/limites/', views.empresa_limites, name='empresa_limites'),
    path('modalidades/', views_programas.modalidades, name='modalidades'),
    path('empresas/<int:pk>/asistente-glt/', asistente.administrar, name='asistente_glt'),
    path('empresas/<int:pk>/pagos-saas/', saas_pagos.conciliacion, name='saas_pagos'),
    path('empresas/<int:pk>/pagos-saas/<int:pago_pk>/comprobante/', saas_pagos.comprobante, name='saas_comprobante'),
    path('empresas/<int:pk>/licencia-saas/', saas_views.administrar_licencia, name='saas_licencia'),
    path('empresas/<int:pk>/solicitudes-saas/', saas_views.administrar_solicitudes, name='saas_solicitudes'),
    path('', views.dashboard, name='dashboard'),
    path('mensajes/', views_mensajes.mensaje_list, name='mensaje_list'),
    path('mensajes/nuevo/', views_mensajes.mensaje_create, name='mensaje_create'),
    path('mensajes/<int:pk>/editar/', views_mensajes.mensaje_update, name='mensaje_update'),
    path('mensajes/<int:pk>/vista-previa/', views_mensajes.mensaje_preview, name='mensaje_preview'),
    path('mensajes/<int:pk>/publicar/', views_mensajes.mensaje_publicar, name='mensaje_publicar'),
    path('mensajes/<int:pk>/pausar/', views_mensajes.mensaje_pausar, name='mensaje_pausar'),
    path('mensajes/<int:pk>/archivar/', views_mensajes.mensaje_archivar, name='mensaje_archivar'),
    path('empresas/', views.empresa_list, name='empresa_list'),
    path('empresas/nueva/', views_programas.alta_programa, name='alta_programa'),
    path('empresas/por-programa/', views_programas.alta_programa),
    path('empresas/alta-tradicional/', views.empresa_create, name='empresa_create'),
    path('empresas/<int:pk>/creada/', views.empresa_created, name='empresa_created'),
    path('empresas/<int:pk>/', views.empresa_detail, name='empresa_detail'),
    path('empresas/<int:pk>/programa/', views_programas.asignar_programa, name='asignar_programa'),
    path('empresas/<int:pk>/editar/', views.empresa_update, name='empresa_update'),
    path('empresas/<int:pk>/soporte/entrar/', views.soporte_entrar, name='soporte_entrar'),
    path('soporte/salir/', views.soporte_salir, name='soporte_salir'),
    path('empresas/<int:pk>/suspender/', views.empresa_suspender, name='empresa_suspender'),
    path('empresas/<int:pk>/reactivar/', views.empresa_reactivar, name='empresa_reactivar'),
    path('empresas/<int:pk>/plan/', views.empresa_cambiar_plan, name='empresa_cambiar_plan'),
    path('empresas/<int:pk>/suscripciones/', views.empresa_suscripciones, name='empresa_suscripciones'),
    path('empresas/<int:pk>/modulos/', views.empresa_modulos, name='empresa_modulos'),
    path(
        'empresas/<int:pk>/usuarios/<int:user_id>/resetear-password/',
        views.empresa_usuario_resetear_password, name='empresa_usuario_resetear_password',
    ),
    path(
        'empresas/<int:pk>/usuarios/<int:user_id>/password-reseteada/',
        views.empresa_usuario_password_reseteada, name='empresa_usuario_password_reseteada',
    ),
]

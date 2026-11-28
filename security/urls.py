from django.urls import path

from . import views

app_name = 'security'

urlpatterns = [
    # Flujo de acceso a un módulo protegido
    path('acceso/<slug:codigo>/', views.gate, name='gate'),
    path('acceso/<slug:codigo>/enviar-codigo/', views.enviar_codigo, name='enviar_codigo'),
    path('acceso/<slug:codigo>/validar-codigo/', views.validar_codigo_view, name='validar_codigo'),
    path('acceso/<slug:codigo>/cerrar/', views.cerrar_modulo, name='cerrar_modulo'),

    # Submenú "Seguridad"
    path('configuracion/', views.config, name='config'),
    path('historial/', views.historial, name='historial'),
    path('tokens/', views.tokens_emitidos, name='tokens_emitidos'),
    path('auditoria/', views.auditoria, name='auditoria'),
    path('roles/', views.roles_privilegios, name='roles'),
]

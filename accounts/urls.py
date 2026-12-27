"""
URLs de la app accounts.
"""

from django.urls import path

from . import accesos_rapidos, views, views_google
from .pin_pos import seguridad_pin

app_name = 'accounts'

urlpatterns = [
    path('google/iniciar/', views_google.iniciar, name='google_inicio'),
    path('google/callback/', views_google.callback, name='google_callback'),
    path('google/registro/', views_google.registro, name='google_registro'),
    path('perfil/seguridad/pin-pos/', seguridad_pin, name='seguridad_pin_pos'),
    path('accesos-rapidos/', accesos_rapidos.personalizar, name='accesos_rapidos'),
    path('login/', views.login_view, name='login'),
    path('login/verificar/', views.login_verificar, name='login_verificar'),
    path('login/reenviar/', views.login_reenviar_codigo, name='login_reenviar_codigo'),
    path('login/empresa/', views.login_seleccionar_empresa, name='login_seleccionar_empresa'),
    path('logout/', views.logout_view, name='logout'),
    path('cambiar-password-obligatorio/', views.cambiar_password_obligatorio, name='cambiar_password_obligatorio'),
    path('dispositivos/', views.dispositivos_confiables, name='dispositivos_confiables'),
    path('dispositivos/<int:pk>/revocar/', views.revocar_dispositivo_view, name='revocar_dispositivo'),
    path('dispositivos/revocar-todos/', views.revocar_todos_dispositivos_view, name='revocar_todos_dispositivos'),
    path('usuarios/', views.user_list, name='user_list'),
    path('usuarios/nuevo/', views.user_create, name='user_create'),
    path('usuarios/<int:pk>/editar/', views.user_update, name='user_update'),
    path('usuarios/<int:pk>/eliminar/', views.user_delete, name='user_delete'),
]

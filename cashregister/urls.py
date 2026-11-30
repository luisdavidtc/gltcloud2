"""
URLs de la app cashregister (Caja).
"""

from django.urls import path

from . import arqueos, views

app_name = 'cashregister'

urlpatterns = [
    path('<int:pk>/resumen-pos/', views.resumen_pos, name='resumen_pos'),
    path('<int:pk>/arqueo-pos/', arqueos.arqueo_pos, name='arqueo_pos'),
    path('arqueos/', arqueos.arqueos, name='arqueos'),
    path('configuracion/', arqueos.configuracion, name='configuracion'),
    path('configuracion/<int:pk>/pin/', arqueos.configuracion_pin, name='configuracion_pin'),
    path('configuracion/<int:pk>/', arqueos.configuracion, name='configuracion_editar'),
    path('<int:pk>/arqueos/', arqueos.parcial, name='parcial'),
    path('<int:pk>/arqueos/<int:arqueo_pk>/ticket/', arqueos.parcial_ticket, name='parcial_ticket'),
    path('estado/', views.cash_status, name='cash_status'),
    path('abrir/', views.cash_open, name='cash_open'),
    path('<int:pk>/', views.session_detail, name='session_detail'),
    path('<int:pk>/movimientos/', views.movement_list, name='movement_list'),
    path('<int:pk>/movimientos/nuevo/', views.movement_create, name='movement_create'),
    path('<int:pk>/cerrar/', views.session_close, name='session_close'),
    path('<int:pk>/cierre/pdf/', views.session_close_pdf, name='session_close_pdf'),
    path('<int:pk>/cierre/ticket/', views.session_close_ticket, name='session_close_ticket'),
]

"""
URLs de la app providers (Proveedores).
"""

from django.urls import path

from . import views

app_name = 'providers'

urlpatterns = [
    path('', views.provider_list, name='provider_list'),
    path('exportar/', views.provider_export_excel, name='provider_export_excel'),
    path('nuevo/', views.provider_create, name='provider_create'),
    path('nuevo/ajax/', views.provider_create_ajax, name='provider_create_ajax'),
    path('<int:pk>/', views.provider_detail, name='provider_detail'),
    path('<int:pk>/editar/', views.provider_update, name='provider_update'),
    path('<int:pk>/eliminar/', views.provider_delete, name='provider_delete'),
    path('<int:pk>/estado/', views.provider_toggle_estado, name='provider_toggle_estado'),
]

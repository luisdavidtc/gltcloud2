"""
URLs de la app clients.
"""

from django.urls import path

from . import views

app_name = 'clients'

urlpatterns = [
    path('', views.client_list, name='client_list'),
    path('nuevo/', views.client_create, name='client_create'),
    path('<int:pk>/editar/', views.client_update, name='client_update'),
    path('<int:pk>/eliminar/', views.client_delete, name='client_delete'),
    # Endpoints AJAX del modal "Nuevo cliente" en el POS de Ventas.
    path('modal/buscar/', views.client_modal_list, name='client_modal_list'),
    path('modal/crear/', views.client_create_ajax, name='client_create_ajax'),
    path('modal/<int:pk>/editar/', views.client_update_ajax, name='client_update_ajax'),
]

from django.urls import path
from . import views, pos_api
app_name = 'cotizaciones'
urlpatterns = [
    path('pos/guardar/', pos_api.guardar, name='pos_guardar'),
    path('pos/cliente/<int:pk>/', pos_api.cliente, name='pos_cliente'),
    path('', views.listado, name='listado'),
    path('nueva/', views.crear, name='crear'),
    path('productos/', views.productos, name='productos'),
    path('<int:pk>/', views.detalle, name='detalle'),
    path('<int:pk>/editar/', views.editar, name='editar'),
    path('<int:pk>/estado/', views.estado, name='estado'),
    path('<int:pk>/convertir/', views.convertir, name='convertir'),
    path('<int:pk>/pdf/', views.pdf, name='pdf'),
    path('<int:pk>/enviar/', views.enviar, name='enviar'),
]

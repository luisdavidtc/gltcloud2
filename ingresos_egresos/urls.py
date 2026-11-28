from django.urls import path

from . import views

app_name = 'ingresos_egresos'

urlpatterns = [
    # Ingresos
    path('ingresos/', views.ingreso_list, name='ingreso_list'),
    path('ingresos/nuevo/', views.ingreso_create, name='ingreso_create'),
    path('ingresos/<int:pk>/', views.ingreso_detail, name='ingreso_detail'),
    path('ingresos/<int:pk>/anular/', views.ingreso_anular, name='ingreso_anular'),
    path('ingresos/clientes/buscar/', views.cliente_buscar, name='cliente_buscar'),
    path('ingresos/clientes/<int:pk>/info/', views.cliente_info, name='cliente_info'),
    path('ingresos/estado-cuenta/', views.estado_cuenta_index, name='estado_cuenta_index'),
    path('ingresos/estado-cuenta/<int:pk>/', views.estado_cuenta, name='estado_cuenta'),
    path('ingresos/estado-cuenta/<int:pk>/usar-saldo/', views.saldo_usar, name='saldo_usar'),
    path('ingresos/saldo-favor/<int:pk>/revertir/', views.saldo_uso_revertir, name='saldo_uso_revertir'),
    # Egresos
    path('egresos/', views.gasto_list, name='gasto_list'),
    path('egresos/nuevo/', views.gasto_create, name='gasto_create'),
    path('egresos/categorias/nueva/', views.categoria_crear, name='categoria_crear'),
    path('egresos/proveedores/buscar/', views.proveedor_buscar, name='proveedor_buscar'),
    path('egresos/<int:pk>/', views.gasto_detail, name='gasto_detail'),
    path('egresos/<int:pk>/anular/', views.gasto_anular, name='gasto_anular'),
]

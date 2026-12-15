from django.urls import path

from . import menu, salon, views

app_name = 'gastronomia'

urlpatterns = [
    path('', views.panel, name='panel'),
    path('mesas/', salon.plano, name='plano'),
    path('mesas/zona/<int:zona_id>/', salon.plano, name='zona'),
    path('mesas/<int:pk>/reservar/', salon.reservar_mesa, name='reservar_mesa'),
    path('estaciones/<slug:codigo>/', salon.estacion, name='estacion'),
    path('comandas/<int:pk>/ticket/', salon.ticket_comanda, name='ticket_comanda'),
    path('mesas/<int:pk>/mover/', salon.mover_mesa, name='mover_mesa'),
    path('mesas/<int:mesa_id>/abrir/', salon.abrir_pedido, name='abrir_mesa'),
    path('para-llevar/abrir/', salon.abrir_pedido, name='abrir_para_llevar'),
    path('pedidos/<int:pk>/', salon.pedido_salon, name='pedido_salon'),
    path('inicio/', menu.inicio, name='inicio'),
    path('menu/', menu.menu, name='menu'),
    path('menu/<int:pk>/editar/', menu.menu, name='menu_editar'),
    path('pedido/', menu.pedido, name='pedido'),
    path('configuracion/', views.configuracion, name='configuracion'),
    path('recetas/', views.recetas, name='recetas'),
    path('recetas/nueva/', views.receta_form, name='receta_nueva'),
    path('recetas/producto/<int:producto_id>/nueva-version/', views.receta_form, name='receta_version'),
    path('recetas/version/<int:pk>/', views.receta_detalle, name='receta_detalle'),
    path('lotes/', views.lotes, name='lotes'),
    path('lotes/nuevo/', views.lote_form, name='lote_nuevo'),
    path('lotes/<int:pk>/', views.lote_form, name='lote_editar'),
    path('insumos/', views.insumo, name='insumo'),
    path('insumos/<int:producto_id>/', views.insumo, name='insumo'),
]

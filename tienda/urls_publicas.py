"""Tienda pública sin login, montada en `/tienda/` (ver erp_config/urls.py)."""

from django.urls import path

from . import consulta_publica, views_editor, views_public as views

app_name = 'tienda_publica'

urlpatterns = [
    path('disenos/imagen/<int:empresa_id>/<uuid:clave>/', views_editor.imagen_diseno, name='imagen_diseno'),
    path('<slug:slug>/', views.catalogo, name='catalogo'),
    path('<slug:slug>/pagina/<slug:pagina>/', views_editor.pagina_publica, name='pagina_visual'),
    path('<slug:slug>/novedades/suscribir/', views_editor.suscribir, name='suscribir_novedades'),
    path('<slug:slug>/producto/<int:pk>/', views.producto, name='producto'),
    path('<slug:slug>/carrito/', views.carrito, name='carrito'),
    path('<slug:slug>/carrito/agregar/<int:pk>/', views.carrito_agregar, name='carrito_agregar'),
    path('<slug:slug>/carrito/actualizar/<int:pk>/', views.carrito_actualizar, name='carrito_actualizar'),
    path('<slug:slug>/carrito/quitar/<int:pk>/', views.carrito_quitar, name='carrito_quitar'),
    path('<slug:slug>/pedido/finalizar/', views.checkout, name='checkout'),
    path('<slug:slug>/pedido/<uuid:token>/', views.pedido, name='pedido'),
    path('<slug:slug>/pedido/<uuid:token>/pagar/', views.pedido_pagar, name='pedido_pagar'),
    path('<slug:slug>/pedido/<uuid:token>/reparto/', views.pedido_reparto, name='pedido_reparto'),
    path('<slug:slug>/pagos/wompi/eventos/', views.wompi_eventos, name='wompi_eventos'),
    path('<slug:slug>/consulta/', consulta_publica.consulta, name='consulta'),
    path('<slug:slug>/seguimiento/', views.seguimiento, name='seguimiento'),
]

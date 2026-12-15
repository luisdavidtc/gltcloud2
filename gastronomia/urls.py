from django.urls import path

from . import menu, views, views_consumo

app_name = 'gastronomia'

urlpatterns = [
    path('', views.panel, name='panel'),
    path('inicio/', menu.inicio, name='inicio'),
    path('menu/', menu.menu, name='menu'),
    path('menu/<int:pk>/editar/', menu.menu, name='menu_editar'),
    path('pedido/', menu.pedido, name='pedido'),
    path('configuracion/', views.configuracion, name='configuracion'),
    path('consumo/producto/<int:pk>/', views_consumo.ficha_consumo, name='ficha_consumo'),
    path('consumo/reporte/', views_consumo.consumo_teorico, name='consumo_teorico'),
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

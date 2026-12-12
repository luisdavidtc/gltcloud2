from django.urls import path

from . import views

app_name = 'gastronomia'

urlpatterns = [
    path('', views.panel, name='panel'),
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

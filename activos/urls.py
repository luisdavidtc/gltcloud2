from django.urls import path
from . import views

app_name = 'activos'

urlpatterns = [
    path('', views.listado, name='listado'),
    path('categorias/', views.categorias, name='categorias'),
    path('categorias/<int:pk>/', views.categorias, name='categoria_editar'),
    path('migracion/', views.migracion, name='migracion'),
    path('migracion/plantilla/', views.plantilla, name='plantilla'),
    path('depreciaciones/', views.depreciaciones, name='depreciaciones'),
    path('exportar/<slug:formato>/', views.exportar, name='exportar'),
    path('<int:pk>/', views.detalle, name='detalle'),
    path('<int:pk>/depreciar/', views.depreciar, name='depreciar'),
    path('<int:pk>/depreciar/<int:depreciacion_pk>/', views.depreciar, name='aprobar'),
    path('<int:pk>/evento/', views.evento, name='evento'),
]

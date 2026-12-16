from django.urls import path

from . import cobro_salon, menu, operacion_salon, personal, views, views_consumo

app_name = 'gastronomia'

urlpatterns = [
    path('', views.panel, name='panel'),
    path('personal/', personal.personal, name='personal'),
    path('salon/', operacion_salon.tablero_salon, name='tablero_salon'),
    path('salon/configurar/', operacion_salon.configurar_salon, name='configurar_salon'),
    path('salon/zonas/<int:zona_id>/', operacion_salon.tablero_salon, name='zona_salon'),
    path('salon/mesas/<int:pk>/abrir/', operacion_salon.abrir_mesa_salon, name='abrir_mesa_salon'),
    path('salon/mesas/<int:pk>/limpia/', operacion_salon.mesa_limpia, name='mesa_limpia'),
    path('salon/cuentas/<int:pk>/', operacion_salon.cuenta_salon, name='cuenta_salon'),
    path('salon/cuentas/<int:pk>/precuenta/', operacion_salon.precuenta_salon, name='precuenta_salon'),
    path('salon/cuentas/<int:pk>/cobrar/', cobro_salon.cobrar_salon, name='cobrar_salon'),
    path('salon/comandas/<slug:estacion>/', operacion_salon.comandas_salon, name='comandas_salon'),
    path('salon/ticket/<int:pk>/', operacion_salon.ticket_salon, name='ticket_salon'),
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

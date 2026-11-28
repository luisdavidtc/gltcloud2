"""
URLs de la app repairs (Servicio Técnico).
"""

from django.urls import path

from . import views, views_comisiones

app_name = 'repairs'

urlpatterns = [
    # Órdenes
    path('', views.order_list, name='order_list'),
    path('nueva/', views.order_create, name='order_create'),
    path('api/clientes/', views.client_search, name='client_search'),
    path('api/foto-equipo/', views.equipo_foto_referencia, name='equipo_foto_referencia'),
    path('<int:pk>/', views.order_detail, name='order_detail'),
    path('<int:pk>/imprimir/', views.order_print, name='order_print'),
    path('<int:pk>/estado/', views.order_update_status, name='order_update_status'),
    path('<int:pk>/facturar/', views.order_invoice, name='order_invoice'),
    path('<int:pk>/repuestos/agregar/', views.order_add_part, name='order_add_part'),
    path('<int:pk>/repuestos/<int:part_pk>/eliminar/', views.order_remove_part, name='order_remove_part'),
    path('<int:pk>/costos/', views.order_update_costs, name='order_update_costs'),
    path('<int:pk>/evidencia/subir/', views.evidence_upload, name='evidence_upload'),
    path('consulta/<uuid:token>/', views.public_order_status, name='public_order_status'),

    # Equipos
    path('equipos/', views.equipo_list, name='equipo_list'),
    path('equipos/nuevo/', views.equipo_create, name='equipo_create'),
    path('equipos/<int:pk>/', views.equipo_detail, name='equipo_detail'),
    path('equipos/<int:pk>/editar/', views.equipo_edit, name='equipo_edit'),

    # Garantías de servicio
    path('garantias/', views.garantia_list, name='garantia_list'),
    path('garantias/nueva/', views.garantia_create, name='garantia_create'),
    path('garantias/<int:pk>/', views.garantia_detail, name='garantia_detail'),
    path('garantias/<int:pk>/reclamo/', views.garantia_reclamo, name='garantia_reclamo'),

    # Historial
    path('historial/', views.historial_list, name='historial_list'),
    path('historial/comisiones/', views_comisiones.comisiones, name='comisiones'),
    path('historial/comisiones/<int:pk>/pagar/', views_comisiones.pagar_comisiones, name='pagar_comisiones'),
    path('historial/comisiones/comprobante/<int:pk>/', views_comisiones.comprobante_comision,
         name='comprobante_comision'),
]

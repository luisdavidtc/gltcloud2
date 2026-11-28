"""
URLs de la app purchases (Compras).
"""

from django.urls import path

from . import views, views_gestion, views_ordenes

app_name = 'purchases'

urlpatterns = [
    path('', views.purchase_list, name='purchase_list'),
    path('gestion/', views_gestion.panel, name='gestion'),
    path('activos/', views_gestion.activos, name='activos'),
    path('adjuntos/<int:pk>/', views_gestion.adjunto, name='adjunto'),
    path('<int:pk>/anular-confirmada/', views_gestion.anular_confirmada, name='anular_confirmada'),
    path('<int:pk>/abonos/', views_gestion.abono, name='abono'),
    path('<int:pk>/abonos/<int:abono_pk>/anular/', views_gestion.reversa, name='abono_anular'),
    path('nueva/', views.purchase_create, name='purchase_create'),
    path('<int:pk>/editar/', views.purchase_create, name='purchase_edit'),
    path('<int:pk>/anular/', views.purchase_borrador_anular, name='purchase_borrador_anular'),
    path('<int:pk>/', views.purchase_detail, name='purchase_detail'),
    path('<int:pk>/comprobante/', views.purchase_pdf, name='purchase_pdf'),
    # Órdenes de compra
    path('ordenes/', views_ordenes.orden_list, name='orden_list'),
    path('ordenes/nueva/', views_ordenes.orden_create, name='orden_create'),
    path('ordenes/<int:pk>/', views_ordenes.orden_detail, name='orden_detail'),
    path('ordenes/<int:pk>/editar/', views_ordenes.orden_create, name='orden_edit'),
    path('ordenes/<int:pk>/enviar/', views_ordenes.orden_enviar, name='orden_enviar'),
    path('ordenes/<int:pk>/aprobar/', views_ordenes.orden_aprobar, name='orden_aprobar'),
    path('ordenes/<int:pk>/cancelar/', views_ordenes.orden_cancelar, name='orden_cancelar'),
    path('ordenes/<int:pk>/imprimir/', views_ordenes.orden_print, name='orden_print'),
    path('ordenes/<int:orden_pk>/recibir/', views_ordenes.recepcion_create, name='recepcion_create'),
    # Recepción de mercancía
    path('recepciones/', views_ordenes.recepcion_list, name='recepcion_list'),
    path('recepciones/<int:pk>/', views_ordenes.recepcion_detail, name='recepcion_detail'),
    path('recepciones/<int:pk>/editar/', views_ordenes.recepcion_create, name='recepcion_edit'),
    path('recepciones/<int:pk>/confirmar/', views_ordenes.recepcion_confirmar, name='recepcion_confirmar'),
    path('recepciones/<int:pk>/anular/', views_ordenes.recepcion_anular, name='recepcion_anular'),
    path('recepciones/<int:pk>/facturar/', views_ordenes.recepcion_facturar, name='recepcion_facturar'),
    path('recepciones/<int:pk>/imprimir/', views_ordenes.recepcion_print, name='recepcion_print'),
    # Endpoints JSON
    path('api/proveedores/', views.provider_search, name='provider_search'),
    path('api/productos/', views.product_search, name='product_search'),
    path('api/productos/rapido/', views.producto_rapido, name='producto_rapido'),
]

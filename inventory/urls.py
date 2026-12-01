"""
URLs de la app inventory.
"""

from django.urls import path

from . import views, views_ajustes, views_bodegas, views_configuracion, views_conteo, views_kardex, views_traslados

from .ia import views as views_ia

app_name = 'inventory'

urlpatterns = [
    path('configuracion/', views_configuracion.configuracion, name='configuracion'),
    # Productos
    path('', views.product_list, name='product_list'),
    path('productos/nuevo/', views.product_create, name='product_create'),
    path('productos/ia/', views_ia.inicio, name='ia_inicio'),
    path('productos/ia/uso/', views_ia.uso, name='ia_uso'),
    path('productos/ia/<uuid:pk>/subir/', views_ia.subir, name='ia_subir'),
    path('productos/ia/<uuid:pk>/', views_ia.revision, name='ia_revision'),
    path('productos/ia/<uuid:pk>/foto/<str:clave>/', views_ia.foto, name='ia_foto'),
    path('productos/ia/<uuid:pk>/producto/<str:formato>/', views_ia.producto, name='ia_producto'),
    path('productos/importar/', views.product_import, name='product_import'),
    path('productos/importar/plantilla/', views.product_import_template, name='product_import_template'),
    path('productos/<int:pk>/editar/', views.product_update, name='product_update'),
    path('productos/<int:pk>/eliminar/', views.product_delete, name='product_delete'),
    path('productos/<int:pk>/archivar/', views.product_toggle_activo, name='product_toggle_activo'),
    # Traslados con confirmación (Fase 2 de sucursales)
    path('traslados/', views_traslados.traslado_list, name='traslado_list'),
    path('traslados/nuevo/', views_traslados.traslado_create, name='traslado_create'),
    path('traslados/<int:pk>/confirmar/', views_traslados.traslado_confirmar, name='traslado_confirmar'),
    path('traslados/<int:pk>/rechazar/', views_traslados.traslado_rechazar, name='traslado_rechazar'),
    path('traslados/<int:pk>/cancelar/', views_traslados.traslado_cancelar, name='traslado_cancelar'),
    path('traslados/lote/<uuid:lote>/confirmar/', views_traslados.lote_confirmar, name='lote_confirmar'),
    path('traslados/lote/<uuid:lote>/rechazar/', views_traslados.lote_rechazar, name='lote_rechazar'),
    path('traslados/lote/<uuid:lote>/cancelar/', views_traslados.lote_cancelar, name='lote_cancelar'),
    # Ajustes de inventario e historial de movimientos
    path('ajustes/', views_ajustes.ajuste_list, name='ajuste_list'),
    path('ajustes/nuevo/', views_ajustes.ajuste_create, name='ajuste_create'),
    path('ajustes/productos/', views_ajustes.ajuste_producto_search, name='ajuste_producto_search'),
    path('ajustes/<int:pk>/', views_ajustes.ajuste_detail, name='ajuste_detail'),
    path('movimientos/', views_ajustes.movimiento_list, name='movimiento_list'),
    # Kardex (derivado del historial de movimientos; solo lectura salvo la conciliación)
    path('kardex/', views_kardex.kardex, name='kardex'),
    path('kardex/productos/', views_kardex.kardex_producto_search, name='kardex_producto_search'),
    path('kardex/exportar/<str:formato>/', views_kardex.kardex_exportar, name='kardex_exportar'),
    path('kardex/conciliar/', views_kardex.kardex_conciliar, name='kardex_conciliar'),
    # Bodegas
    path('bodegas/', views_bodegas.bodega_list, name='bodega_list'),
    path('bodegas/nueva/', views_bodegas.bodega_create, name='bodega_create'),
    path('bodegas/existencias/', views_bodegas.existencia_list, name='existencia_list'),
    path('bodegas/trasladar/', views_bodegas.bodega_trasladar, name='bodega_trasladar'),
    path('bodegas/traslados/', views_bodegas.traslado_bodega_list, name='traslado_bodega_list'),
    path('bodegas/<int:pk>/', views_bodegas.bodega_detail, name='bodega_detail'),
    path('bodegas/<int:pk>/editar/', views_bodegas.bodega_edit, name='bodega_edit'),
    path('bodegas/<int:pk>/principal/', views_bodegas.bodega_principal, name='bodega_principal'),
    path('bodegas/<int:pk>/activar/', views_bodegas.bodega_toggle, name='bodega_toggle'),
    path('bodegas/<int:pk>/asignar/', views_bodegas.bodega_asignar, name='bodega_asignar'),
    path('bodegas/<int:pk>/quitar/', views_bodegas.bodega_quitar, name='bodega_quitar'),
    # Conteo físico
    path('conteos/', views_conteo.conteo_list, name='conteo_list'),
    path('conteos/iniciar/', views_conteo.conteo_iniciar, name='conteo_iniciar'),
    path('conteos/historial/', views_conteo.conteo_historial, name='conteo_historial'),
    path('conteos/<int:pk>/', views_conteo.conteo_detail, name='conteo_detail'),
    path('conteos/<int:pk>/guardar/', views_conteo.conteo_guardar, name='conteo_guardar'),
    path('conteos/<int:pk>/recontar/', views_conteo.conteo_recontar, name='conteo_recontar'),
    path('conteos/<int:pk>/aprobar/', views_conteo.conteo_aprobar, name='conteo_aprobar'),
    path('conteos/<int:pk>/cancelar/', views_conteo.conteo_cancelar, name='conteo_cancelar'),
    path('conteos/<int:pk>/pdf/', views_conteo.conteo_pdf, name='conteo_pdf'),
    # Categorías
    path('categorias/', views.category_list, name='category_list'),
    path('categorias/nueva/', views.category_create, name='category_create'),
    path('categorias/<int:pk>/editar/', views.category_update, name='category_update'),
    path('categorias/<int:pk>/eliminar/', views.category_delete, name='category_delete'),
]

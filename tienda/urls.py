"""Panel de la empresa, montado en `/tienda-online/` (ver erp_config/urls.py)."""

from django.urls import path

from . import domicilios_views as domicilios
from . import guias_views, views_admin as views, views_editor

app_name = 'tienda'

urlpatterns = [
    path('', views.resumen, name='resumen'),
    path('pagos/', views.pagos_config, name='pagos'),
    path('diseno/', views.diseno, name='diseno'),
    path('diseno/editor/codigo/', views_editor.editor_codigo, name='editor_codigo'),
    path('diseno/editor/', views_editor.editor, name='editor_visual'),
    path('diseno/editor/acciones/', views_editor.acciones, name='editor_acciones'),
    path('diseno/editor/imagen/', views_editor.subir_imagen, name='editor_imagen'),
    path('diseno/restaurar/', views.diseno_restaurar, name='diseno_restaurar'),
    path('diseno/vista-previa/<slug:codigo>/', views.diseno_previa, name='diseno_previa'),
    path('diseno/banners/nuevo/', views.banner_form, name='banner_nuevo'),
    path('diseno/banners/<int:pk>/', views.banner_form, name='banner_editar'),
    path('diseno/banners/<int:pk>/eliminar/', views.banner_eliminar, name='banner_eliminar'),
    path('catalogo/', views.catalogo, name='catalogo'),
    path('catalogo/nuevo/', views.catalogo_producto, name='catalogo_producto_nuevo'),
    path('catalogo/<int:pk>/editar/', views.catalogo_producto, name='catalogo_producto_editar'),
    path('catalogo/<int:pk>/visibilidad/', views.catalogo_visibilidad, name='catalogo_visibilidad'),
    path('catalogo/<int:pk>/destacar/', views.destacar_producto, name='destacar_producto'),
    path('catalogo/<int:pk>/fotos/', views.producto_fotos, name='producto_fotos'),
    path('catalogo/<int:pk>/fotos/<int:foto_pk>/eliminar/', views.producto_foto_eliminar, name='producto_foto_eliminar'),
    path('pedidos/', views.pedidos, name='pedidos'),
    path('pedidos/<int:pk>/', views.pedido_detalle, name='pedido_detalle'),
    path('pedidos/<int:pk>/guias/interna/', guias_views.interna, name='guia_interna'),
    path('pedidos/<int:pk>/guias/nueva/', guias_views.editar, name='guia_nueva'),
    path('pedidos/<int:pk>/guias/imprimir/', guias_views.imprimir, name='guia_imprimir'),
    path('pedidos/<int:pk>/guias/<int:guia_id>/', guias_views.editar, name='guia_editar'),
    path('pedidos/<int:pk>/guias/<int:guia_id>/imprimir/', guias_views.imprimir, name='guia_imprimir_individual'),
    path('pedidos/<int:pk>/guias/<int:guia_id>/adjunto/', guias_views.adjunto, name='guia_adjunto'),
    path('pedidos/<int:pk>/estado/', views.pedido_estado, name='pedido_estado'),
    path('pedidos/<int:pk>/facturar/', views.pedido_facturar, name='pedido_facturar'),
    path('configuracion/', views.configuracion, name='configuracion'),
    path('domicilios/buscar-ubicacion/', domicilios.buscar_ubicacion, name='domicilios_buscar_ubicacion'),
    path('domicilios/', domicilios.panel, name='domicilios_panel'),
    path('domicilios/alertas/', domicilios.alertas, name='domicilios_alertas'),
    path('pedidos/<int:pk>/recogida/', domicilios.asignacion, name='domicilio_asignacion'),
    path('repartidor/', domicilios.portal, name='domiciliario_panel'),
    path('repartidor/disponibilidad/', domicilios.disponibilidad, name='domiciliario_disponibilidad'),
    path('repartidor/<uuid:token>/', domicilios.servicio, name='domiciliario_servicio'),
    path('domicilios/evidencia/<int:pk>/', domicilios.foto, name='domicilio_foto'),
]

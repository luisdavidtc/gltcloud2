"""
URLs de la app sales (Ventas).
"""

from django.urls import path

from . import views, views_acciones, views_garantias, views_notas, views_responsables

from .pos_voz import comando_pos

app_name = 'sales'

urlpatterns = [
    path('pos/comando/', comando_pos, name='comando_pos'),
    path('', views.sale_list, name='sale_list'),
    path('nueva/', views.sale_create, name='sale_create'),
    path('responsables/', views_responsables.responsables, name='responsables'),
    path('responsables/<int:pk>/estado/', views_responsables.responsable_estado, name='responsable_estado'),
    path('cupon/validar/', views.validar_cupon_pos, name='validar_cupon_pos'),
    path('<int:pk>/', views.sale_detail, name='sale_detail'),
    path('<int:pk>/imprimir/', views.sale_print, name='sale_print'),
    path('<int:pk>/anular/', views.sale_void, name='sale_void'),
    # Acciones de factura (PDF, correo, WhatsApp) — no modifican la venta
    path('<int:pk>/cambiar-pago/', views_acciones.sale_cambiar_pago, name='sale_cambiar_pago'),
    path('garantias/', views_garantias.garantia_list, name='garantia_list'),
    path('garantias/<int:pk>/', views_garantias.garantia_detail, name='garantia_detail'),
    path('garantias/<int:pk>/reclamo/', views_garantias.garantia_reclamo, name='garantia_reclamo'),
    path('garantias/<int:pk>/whatsapp/', views_garantias.garantia_whatsapp, name='garantia_whatsapp'),
    path('<int:pk>/garantia/', views_garantias.garantia_nueva, name='garantia_nueva'),
    path('<int:pk>/nota-credito/', views_notas.nota_credito_nueva, name='nota_credito_nueva'),
    path('<int:pk>/nota-debito/', views_notas.nota_debito_nueva, name='nota_debito_nueva'),
    path('<int:pk>/notas/<int:nota_pk>/', views_notas.nota_detail, name='nota_detail'),
    path('<int:pk>/notas/<int:nota_pk>/pdf/', views_notas.nota_pdf, name='nota_pdf'),
    path('<int:pk>/historial/', views_acciones.sale_historial, name='sale_historial'),
    path('<int:pk>/pdf/', views_acciones.sale_pdf, name='sale_pdf'),
    path('<int:pk>/enviar-correo/', views_acciones.sale_email, name='sale_email'),
    path('<int:pk>/whatsapp/', views_acciones.sale_whatsapp, name='sale_whatsapp'),
    path('<int:pk>/envios/<int:envio_pk>/reintentar/', views_acciones.envio_reintentar, name='envio_reintentar'),
    # Endpoints JSON
    path('api/clientes/', views.client_search, name='client_search'),
    path('api/productos/', views.product_search, name='product_search'),
]

"""
URLs de la app company.
"""

from django.urls import path

from tenants import onboarding, onboarding_documentos

from . import views, views_migraciones, views_tesoreria
from .views_ia import inteligencia_artificial

app_name = 'company'

urlpatterns = [
    path('integraciones/inteligencia-artificial/', inteligencia_artificial, name='inteligencia_artificial'),
    path('asistente/muestra/<slug:formato>/', onboarding_documentos.muestra, name='onboarding_muestra'),
    path('asistente/', onboarding.asistente, name='onboarding'),
    path('', views.company_config, name='config'),
    path('migraciones/', views_migraciones.inicio, name='migraciones'),
    path('migraciones/plantilla/<slug:tipo>/', views_migraciones.plantilla, name='migracion_plantilla'),
    path('migraciones/<int:pk>/', views_migraciones.detalle, name='migracion_detalle'),
    path('migraciones/<int:pk>/fila/<int:numero>/', views_migraciones.fila, name='migracion_fila'),
    path('sucursales/', views.sucursales_lista, name='sucursales'),
    path('metodos-pago/cupones/guardar/', views.cupon_guardar, name='cupon_guardar'),
    path('metodos-pago/crear/', views.payment_method_create, name='payment_method_create'),
    path('metodos-pago/<int:pk>/editar/', views.payment_method_edit, name='payment_method_edit'),
    path('metodos-pago/<int:pk>/movimientos/', views_tesoreria.metodo_pago_movimientos, name='metodo_pago_movimientos'),
    path('metodos-pago/<int:pk>/movimientos/nuevo/', views_tesoreria.metodo_pago_movimiento_crear, name='metodo_pago_movimiento_crear'),
    path('metodos-pago/<int:pk>/sincronizar-cierres/', views_tesoreria.metodo_pago_sincronizar_cierres, name='metodo_pago_sincronizar_cierres'),
    path('metodos-pago/<int:pk>/activar-desactivar/', views.payment_method_toggle, name='payment_method_toggle'),
    path('metodos-pago/<int:pk>/eliminar/', views.payment_method_delete, name='payment_method_delete'),
    path(
        'metodos-pago/<int:pk>/orden/<str:direccion>/',
        views.payment_method_reorder,
        name='payment_method_reorder',
    ),
]

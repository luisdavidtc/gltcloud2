from django.urls import path

from . import views

app_name = 'creditos'

urlpatterns = [
    path('', views.credito_list, name='credito_list'),
    path('registrar/', views.credito_registrar, name='credito_registrar'),
    path('cuotas/', views.cuota_list, name='cuota_list'),
    path('pagos/', views.pago_list, name='pago_list'),
    path('mora/', views.mora_list, name='mora_list'),
    path('mora/liquidar/', views.mora_liquidar, name='mora_liquidar'),
    path('historial/', views.historial_list, name='historial_list'),
    path('cartera/', views.cartera_reporte, name='cartera'),
    path('cartera/excel/', views.cartera_excel, name='cartera_excel'),
    path('cartera/pdf/', views.cartera_pdf, name='cartera_pdf'),
    path('cliente/<int:cliente_id>/estado-cuenta/', views.estado_cuenta_cliente, name='estado_cuenta_cliente'),
    path('<int:pk>/', views.credito_detail, name='credito_detail'),
    path('<int:pk>/abonar/', views.credito_abonar, name='credito_abonar'),
    path('<int:pk>/plan/', views.credito_plan, name='credito_plan'),
    path('<int:pk>/historial/', views.credito_historial, name='credito_historial'),
    path('<int:pk>/estado-cuenta/', views.estado_cuenta, name='estado_cuenta'),
    path('<int:pk>/estado-cuenta/excel/', views.estado_cuenta_excel, name='estado_cuenta_excel'),
    path('<int:pk>/estado-cuenta/pdf/', views.estado_cuenta_pdf, name='estado_cuenta_pdf'),
]

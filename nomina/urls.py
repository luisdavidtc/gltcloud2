from django.urls import path

from . import views

app_name = 'nomina'

urlpatterns = [
    # Dashboard
    path('', views.dashboard, name='dashboard'),

    # Empleados
    path('empleados/', views.empleado_list, name='empleado_list'),
    path('empleados/nuevo/', views.empleado_create, name='empleado_create'),
    path('empleados/<int:pk>/', views.empleado_detail, name='empleado_detail'),
    path('empleados/<int:pk>/editar/', views.empleado_edit, name='empleado_edit'),
    path('empleados/<int:pk>/contrato/', views.contrato_create, name='contrato_create'),
    path('empleados/buscar/', views.empleado_buscar, name='empleado_buscar'),

    # Anticipos
    path('anticipos/', views.anticipo_list, name='anticipo_list'),

    # Novedades
    path('novedades/', views.novedad_list, name='novedad_list'),
    path('novedades/nueva/', views.novedad_create, name='novedad_create'),

    # Períodos y liquidaciones
    path('periodos/', views.periodo_list, name='periodo_list'),
    path('periodos/nuevo/', views.periodo_create, name='periodo_create'),
    path('periodos/<int:pk>/', views.periodo_detail, name='periodo_detail'),
    path('periodos/<int:pk>/liquidar/', views.periodo_liquidar, name='periodo_liquidar'),
    path('liquidaciones/<int:pk>/', views.liquidacion_detail, name='liquidacion_detail'),
    path('liquidaciones/<int:pk>/pagar/', views.liquidacion_pagar, name='liquidacion_pagar'),
    path('liquidaciones/<int:pk>/pdf/', views.liquidacion_pdf, name='liquidacion_pdf'),
    path('periodos/<int:pk>/pdfs/', views.periodo_pdfs_zip, name='periodo_pdfs_zip'),

    # Reportes
    path('reportes/', views.reportes, name='reportes'),
]

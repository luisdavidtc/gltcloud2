"""
URLs de la app reports (Reportes).
"""

from django.urls import path

from . import views

app_name = 'reports'

urlpatterns = [
    path('', views.index, name='index'),
    path('dashboard/', views.dashboard, name='dashboard'),

    # Ventas del día
    path('ventas-del-dia/', views.ventas_dia, name='ventas_dia'),
    path('ventas-del-dia/excel/', views.ventas_dia_excel, name='ventas_dia_excel'),
    path('ventas-del-dia/pdf/', views.ventas_dia_pdf, name='ventas_dia_pdf'),
    path('ventas-del-dia/ticket/', views.ventas_dia_ticket, name='ventas_dia_ticket'),

    # Ventas por rango de fechas
    path('ventas-por-rango/', views.ventas_rango, name='ventas_rango'),
    path('ventas-por-rango/excel/', views.ventas_rango_excel, name='ventas_rango_excel'),
    path('ventas-por-rango/pdf/', views.ventas_rango_pdf, name='ventas_rango_pdf'),

    # Productos más vendidos
    path('productos-mas-vendidos/', views.top_productos, name='top_productos'),
    path('productos-mas-vendidos/excel/', views.top_productos_excel, name='top_productos_excel'),
    path('productos-mas-vendidos/pdf/', views.top_productos_pdf, name='top_productos_pdf'),

    # Inventario
    path('inventario/', views.inventario, name='inventario'),
    path('inventario/excel/', views.inventario_excel, name='inventario_excel'),
    path('inventario/pdf/', views.inventario_pdf, name='inventario_pdf'),

    # Clientes
    path('clientes/', views.clientes, name='clientes'),
    path('clientes/excel/', views.clientes_excel, name='clientes_excel'),
    path('clientes/pdf/', views.clientes_pdf, name='clientes_pdf'),
    path('clientes/<int:pk>/historial/', views.cliente_historial, name='cliente_historial'),

    # Proveedores y compras
    path('proveedores/', views.proveedores, name='proveedores'),
    path('proveedores/excel/', views.proveedores_excel, name='proveedores_excel'),
    path('proveedores/pdf/', views.proveedores_pdf, name='proveedores_pdf'),

    # Caja
    path('caja/', views.caja, name='caja'),
    path('caja/excel/', views.caja_excel, name='caja_excel'),
    path('caja/pdf/', views.caja_pdf, name='caja_pdf'),
    path('caja/ticket/', views.caja_ticket, name='caja_ticket'),

    # Gastos
    path('gastos/', views.gastos, name='gastos'),
    path('gastos/excel/', views.gastos_excel, name='gastos_excel'),
    path('gastos/pdf/', views.gastos_pdf, name='gastos_pdf'),

    # Reparaciones / Servicio técnico
    path('reparaciones/', views.reparaciones, name='reparaciones'),
    path('reparaciones/excel/', views.reparaciones_excel, name='reparaciones_excel'),
    path('reparaciones/pdf/', views.reparaciones_pdf, name='reparaciones_pdf'),
]

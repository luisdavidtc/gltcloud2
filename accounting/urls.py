"""
URLs de la app accounting (Contabilidad).
"""

from django.urls import path

from . import captura, views, vistas_perfiles

app_name = 'accounting'

urlpatterns = [
    path('', views.dashboard, name='dashboard'),
    path('capturar-documentos/', captura.capturar_documentos, name='capturar_documentos'),
    # Plan de cuentas
    path('plan-cuentas/', views.plan_cuentas, name='plan_cuentas'),
    path('plan-cuentas/nueva/', views.plan_cuentas_crear, name='plan_cuentas_crear'),
    path('plan-cuentas/sembrar/', views.plan_cuentas_sembrar, name='plan_cuentas_sembrar'),
    path('plan-cuentas/<int:pk>/editar/', views.plan_cuentas_editar, name='plan_cuentas_editar'),
    path('plan-cuentas/<int:pk>/desactivar/', views.plan_cuentas_desactivar, name='plan_cuentas_desactivar'),
    path('plan-cuentas/<int:pk>/eliminar/', views.plan_cuentas_eliminar, name='plan_cuentas_eliminar'),
    path('saldos-iniciales/', views.saldos_iniciales, name='saldos_iniciales'),
    path('configuracion/perfiles-inventario/', vistas_perfiles.perfiles_inventario, name='perfiles_inventario'),
    # Configuración contable
    path('configuracion/', views.configuracion, name='configuracion'),
    path('configuracion/periodo/crear/', views.periodo_crear, name='periodo_crear'),
    path('configuracion/periodo/<int:pk>/cerrar/', views.periodo_cerrar, name='periodo_cerrar'),
    path('configuracion/periodo/<int:pk>/reabrir/', views.periodo_reabrir, name='periodo_reabrir'),
    path('configuracion/impuesto/crear/', views.impuesto_crear, name='impuesto_crear'),
    path('configuracion/impuesto/<int:pk>/editar/', views.impuesto_editar, name='impuesto_editar'),
    # Asientos contables
    path('asientos/', views.asientos_list, name='asientos_list'),
    path('asientos/nuevo/', views.asientos_crear, name='asientos_crear'),
    path('asientos/<int:pk>/', views.asientos_detail, name='asientos_detail'),
    path('asientos/<int:pk>/contabilizar/', views.asientos_contabilizar, name='asientos_contabilizar'),
    path('asientos/<int:pk>/anular/', views.asientos_anular, name='asientos_anular'),
    # Comprobantes
    path('comprobantes/', views.comprobantes_list, name='comprobantes_list'),
    path('comprobantes/nuevo/', views.comprobantes_crear, name='comprobantes_crear'),
    path('comprobantes/<int:pk>/', views.comprobantes_detail, name='comprobantes_detail'),
    path('comprobantes/<int:pk>/editar/', views.comprobantes_editar, name='comprobantes_editar'),
    path('comprobantes/<int:pk>/anular/', views.comprobantes_anular, name='comprobantes_anular'),
    # Conciliación bancaria
    path('conciliacion/', views.conciliacion_list, name='conciliacion_list'),
    path('conciliacion/nuevo/', views.conciliacion_crear, name='conciliacion_crear'),
    path('conciliacion/<int:pk>/', views.conciliacion_detail, name='conciliacion_detail'),
    path('conciliacion/<int:pk>/linea/', views.conciliacion_agregar_linea, name='conciliacion_agregar_linea'),
    path('conciliacion/<int:pk>/auto/', views.conciliacion_auto, name='conciliacion_auto'),
    path('conciliacion/<int:pk>/cerrar/', views.conciliacion_cerrar, name='conciliacion_cerrar'),
    path('conciliacion/linea/<int:linea_id>/conciliar/', views.conciliacion_linea, name='conciliacion_linea'),
    path('conciliacion/linea/<int:linea_id>/desconciliar/', views.conciliacion_desconciliar, name='conciliacion_desconciliar'),
    # Libros contables
    path('diario-general/', views.diario_general, name='diario_general'),
    path('libro-mayor/', views.libro_mayor, name='libro_mayor'),
    path('libro-mayor/<int:cuenta_id>/', views.libro_mayor_cuenta, name='libro_mayor_cuenta'),
    path('balance-prueba/', views.balance_prueba, name='balance_prueba'),
    # Estados financieros y cartera
    path('balance-general/', views.balance_general, name='balance_general'),
    path('estado-resultados/', views.estado_resultados, name='estado_resultados'),
    path('cuentas-por-cobrar/', views.cuentas_por_cobrar, name='cuentas_por_cobrar'),
    path('cuentas-por-pagar/', views.cuentas_por_pagar, name='cuentas_por_pagar'),
    # Bancos (tesorería)
    path('bancos/', views.bancos, name='bancos'),
    path('bancos/traslado/', views.bancos_traslado, name='bancos_traslado'),
    # Catch-all de módulos aún no implementados (debe ir al final)
    path('<slug:codigo>/', views.en_desarrollo, name='en_desarrollo'),
]

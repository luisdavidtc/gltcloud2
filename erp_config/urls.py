"""
Configuración de URLs principal para el proyecto erp_config.
"""

from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path
from django.views.generic import TemplateView

from purchases.views_facturas import scan_factura
from sales.pin_eliminacion import validar_pin_eliminacion
from tienda.consulta_publica import consulta_general

urlpatterns = [
    path('consulta/', consulta_general, name='consulta_general'),
    path('integraciones/whatsapp/webhook/', include('whatsapp_bot.urls')),
    path('privacidad/', TemplateView.as_view(template_name='legal/privacidad.html'), name='privacidad'),
    path('terminos/', TemplateView.as_view(template_name='legal/terminos.html'), name='terminos'),
    path('api/pos/validar-pin-eliminacion', validar_pin_eliminacion, name='validar_pin_eliminacion'),
    path('api/compras/scan-factura', scan_factura, name='scan_factura'),
    path("cotizaciones/", include("cotizaciones.urls", namespace="cotizaciones")),
    path('admin/', admin.site.urls),
    path('', include('dashboard.urls')),
    path('modulo/', include('core.urls')),
    path('registro/', include('tenants.registro_urls')),
    path('cuentas/', include('accounts.urls')),
    path('clientes/', include('clients.urls')),
    path('inventario/', include('inventory.urls')),
    path('ventas/', include('sales.urls')),
    path('servicio/', include('repairs.urls')),
    path('configuracion/', include('company.urls')),
    path('proveedores/', include('providers.urls')),
    path('compras/', include('purchases.urls')),
    path('activos-fijos/', include('activos.urls')),
    path('caja/', include('cashregister.urls')),
    path('creditos/', include('creditos.urls')),
    path('movimientos/', include('ingresos_egresos.urls')),
    path('nomina/', include('nomina.urls')),
    path('reportes/', include('reports.urls')),
    path('superadmin/', include('platform_admin.urls')),
    path('avisos/', include('platform_admin.urls_mensajes')),
    path('licencia/', include('tenants.urls')),
    path('seguridad/', include('security.urls')),
    path('contabilidad/', include('accounting.urls')),
    # Tienda Online: panel de la empresa (requiere login + módulo activo) y
    # tienda pública por slug de empresa (sin login).
    path('tienda-online/', include('tienda.urls', namespace='tienda')),
    path('gastronomia/', include('gastronomia.urls')),
    path('tienda/', include('tienda.urls_publicas', namespace='tienda_publica')),
    # GLT Cloud Municipal (Fase 1, solo estructura demostrativa).
    path('municipal/', include('municipal.urls', namespace='municipal')),
    # Portal ciudadano: público, sin la sesión del ERP (ver portal_ciudadano/).
    path('portal/', include('portal_ciudadano.urls', namespace='portal')),
]

# Servir archivos de medios en modo desarrollo
if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
    urlpatterns += static(settings.STATIC_URL, document_root=settings.STATICFILES_DIRS[0])

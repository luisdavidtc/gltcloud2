"""
Vista genérica y reutilizable para los ítems del sidebar que todavía no
tienen lógica de negocio implementada (etiqueta "🚧 Próximamente" en el
menú definitivo de GLT ERP Cloud).

Es una sola vista parametrizada por `codigo` + una sola plantilla
(`templates/core/en_desarrollo.html`) para evitar crear una página por
cada módulo futuro (Remisiones, Factura electrónica, Compras, Créditos,
Conteo físico, etc.). Cuando un módulo pase de "Próximamente" a
implementado de verdad, simplemente se quita su entrada de
`CATALOGO_PROXIMAMENTE` y se le da su propia app/vista — no hay que
"desconectar" nada más porque esta vista no toca modelos ni contiene
lógica de negocio.

`CATALOGO_PROXIMAMENTE` es solo metadata de presentación (título,
descripción, ícono y a qué sección del sidebar pertenece, para que la
sección correspondiente se mantenga resaltada como activa). No tiene
relación con `platform_admin.models.Modulo` (el catálogo real de
módulos contratables por empresa): un ítem puede estar "Próximamente"
aunque su módulo padre (ej. 'ventas') sí esté activo para la empresa.
"""

from django.contrib.auth.decorators import login_required
from django.http import Http404
from django.shortcuts import redirect, render

# Metadata de presentación de cada ítem "Próximamente" del sidebar.
# Clave: código corto usado en la URL (/modulo/<codigo>/).
# 'seccion_activa': mismo valor que ya usan las vistas reales para que
# `templates/base.html` mantenga resaltada (y expandida) la sección del
# sidebar a la que pertenece este ítem.
CATALOGO_PROXIMAMENTE = {
    # Facturación
    'remisiones': {
        'titulo': 'Remisiones', 'icono': 'bi-truck', 'seccion_activa': 'ventas',
    },
    'factura-electronica': {
        'titulo': 'Factura electrónica', 'icono': 'bi-file-earmark-medical', 'seccion_activa': 'ventas',
    },
    'despachos': {
        'titulo': 'Despachos', 'icono': 'bi-box-arrow-up-right', 'seccion_activa': 'ventas',
    },
    'pendientes-facturar': {
        'titulo': 'Pendientes por facturar', 'icono': 'bi-hourglass-split', 'seccion_activa': 'ventas',
    },
    'cotizaciones': {
        'titulo': 'Cotizaciones', 'icono': 'bi-file-earmark-text', 'seccion_activa': 'ventas',
    },
    'notas-credito': {
        'titulo': 'Notas crédito', 'icono': 'bi-receipt-cutoff', 'seccion_activa': 'ventas',
    },
    # Inventario
    'inventario-marcas': {
        'titulo': 'Marcas', 'icono': 'bi-tags', 'seccion_activa': 'inventario',
    },
    'inventario-ajustes': {
        'titulo': 'Ajustes de inventario', 'icono': 'bi-sliders2', 'seccion_activa': 'inventario',
    },
    'inventario-movimientos': {
        'titulo': 'Movimientos', 'icono': 'bi-arrow-left-right', 'seccion_activa': 'inventario',
    },
    'bodegas': {
        'titulo': 'Bodegas', 'icono': 'bi-building', 'seccion_activa': 'inventario',
    },
    'traslados-sucursales': {
        'titulo': 'Traslados entre sucursales', 'icono': 'bi-arrow-left-right', 'seccion_activa': 'inventario',
    },
    'kardex': {
        'titulo': 'Kardex', 'icono': 'bi-journal-text', 'seccion_activa': 'inventario',
    },
    # Compras (módulo completo, sin app propia todavía)
    'compras-ordenes': {
        'titulo': 'Órdenes de compra', 'icono': 'bi-cart-plus', 'seccion_activa': 'compras',
    },
    'compras-recepcion': {
        'titulo': 'Recepción de mercancía', 'icono': 'bi-box-seam', 'seccion_activa': 'compras',
    },
    'compras-gastos': {
        'titulo': 'Gastos', 'icono': 'bi-cash-stack', 'seccion_activa': 'compras',
    },
    'compras-historial': {
        'titulo': 'Historial de compras', 'icono': 'bi-clock-history', 'seccion_activa': 'compras',
    },
    # Créditos (módulo completo, sin app propia todavía)
    'creditos-activos': {
        'titulo': 'Créditos activos', 'icono': 'bi-credit-card', 'seccion_activa': 'creditos',
    },
    'creditos-registrar': {
        'titulo': 'Registrar crédito', 'icono': 'bi-plus-circle', 'seccion_activa': 'creditos',
    },
    'creditos-cuotas': {
        'titulo': 'Cuotas', 'icono': 'bi-list-ol', 'seccion_activa': 'creditos',
    },
    'creditos-pagos': {
        'titulo': 'Pagos', 'icono': 'bi-cash-coin', 'seccion_activa': 'creditos',
    },
    'creditos-mora': {
        'titulo': 'Mora', 'icono': 'bi-exclamation-triangle', 'seccion_activa': 'creditos',
    },
    'creditos-historial': {
        'titulo': 'Historial', 'icono': 'bi-clock-history', 'seccion_activa': 'creditos',
    },
    # Caja
    'arqueos': {
        'titulo': 'Arqueos', 'icono': 'bi-calculator', 'seccion_activa': 'caja',
    },
    # Servicio Técnico
    'servicio-equipos': {
        'titulo': 'Equipos', 'icono': 'bi-phone', 'seccion_activa': 'servicio',
    },
    'servicio-garantias': {
        'titulo': 'Garantías', 'icono': 'bi-shield-check', 'seccion_activa': 'servicio',
    },
    'servicio-historial': {
        'titulo': 'Historial', 'icono': 'bi-clock-history', 'seccion_activa': 'servicio',
    },
    # Contabilidad y Nómina (módulos completos aún sin app propia)
    'contabilidad': {
        'titulo': 'Contabilidad', 'icono': 'bi-calculator', 'seccion_activa': 'contabilidad',
    },
    'nomina-electronica': {
        'titulo': 'Nómina electrónica', 'icono': 'bi-people-fill', 'seccion_activa': 'nomina',
    },
    # Configuración (Centro de Configuración del ERP)
    'config-inventario': {
        'titulo': 'Inventario', 'icono': 'bi-box-seam', 'seccion_activa': 'configuracion_empresa',
    },
    'config-compras': {
        'titulo': 'Compras', 'icono': 'bi-cart-plus', 'seccion_activa': 'configuracion_empresa',
    },
    'config-caja': {
        'titulo': 'Caja', 'icono': 'bi-cash-coin', 'seccion_activa': 'configuracion_empresa',
    },
    'config-impresoras': {
        'titulo': 'Impresoras', 'icono': 'bi-printer', 'seccion_activa': 'configuracion_empresa',
    },
    'config-integraciones': {
        'titulo': 'Integraciones', 'icono': 'bi-plug', 'seccion_activa': 'configuracion_empresa',
    },
    'config-correo': {
        'titulo': 'Correo', 'icono': 'bi-envelope', 'seccion_activa': 'configuracion_empresa',
    },
    'config-whatsapp': {
        'titulo': 'WhatsApp', 'icono': 'bi-whatsapp', 'seccion_activa': 'configuracion_empresa',
    },
    'config-api': {
        'titulo': 'API', 'icono': 'bi-code-slash', 'seccion_activa': 'configuracion_empresa',
    },
    'config-sucursales': {
        'titulo': 'Sucursales', 'icono': 'bi-diagram-3', 'seccion_activa': 'configuracion_empresa',
    },
    'config-licencia': {
        'titulo': 'Licencia', 'icono': 'bi-patch-check', 'seccion_activa': 'configuracion_empresa',
    },
    'config-plan': {
        'titulo': 'Plan contratado', 'icono': 'bi-card-checklist', 'seccion_activa': 'configuracion_empresa',
    },
    'config-seguridad': {
        'titulo': 'Seguridad', 'icono': 'bi-shield-lock', 'seccion_activa': 'configuracion_empresa',
    },
    'config-respaldos': {
        'titulo': 'Respaldos', 'icono': 'bi-cloud-arrow-up', 'seccion_activa': 'configuracion_empresa',
    },
    'config-variables': {
        'titulo': 'Variables del sistema', 'icono': 'bi-sliders', 'seccion_activa': 'configuracion_empresa',
    },
}


@login_required
def modulo_en_desarrollo(request, codigo):
    """Pantalla genérica "Módulo en desarrollo" para cualquier ítem del
    sidebar marcado como "🚧 Próximamente". Un 404 si `codigo` no está
    en el catálogo evita URLs inventadas/arbitrarias."""
    if codigo == 'factura-electronica':
        from django.core.exceptions import PermissionDenied
        from core.modulos import empresa_tiene_modulo
        if not empresa_tiene_modulo(getattr(request, 'empresa', None), 'facturacion'):
            raise PermissionDenied
    if codigo == 'config-variables':
        return redirect('tenants:saas_variables')
    if codigo == 'config-compras':
        return redirect('purchases:gestion')
    if codigo == 'arqueos':
        return redirect('cashregister:arqueos')
    if codigo == 'config-caja':
        return redirect('cashregister:configuracion')
    info = CATALOGO_PROXIMAMENTE.get(codigo)
    if info is None:
        raise Http404('Módulo no reconocido.')

    contexto = {
        'titulo_modulo': info['titulo'],
        'icono_modulo': info.get('icono', 'bi-tools'),
        'seccion_activa': info.get('seccion_activa', ''),
    }
    return render(request, 'core/en_desarrollo.html', contexto)

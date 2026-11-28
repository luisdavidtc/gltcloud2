"""
Context processors de la app core.
"""

from django.conf import settings


def version_context(request):
    """Expone el nombre y la versión del sistema (settings.ERP_NOMBRE /
    settings.ERP_VERSION) a todos los templates, para que el pie del menú
    lateral (y cualquier otro lugar que la necesite) no tenga el número de
    versión escrito a mano — se actualiza en un solo lugar (settings.py)."""
    return {
        'erp_nombre': getattr(settings, 'ERP_NOMBRE', 'ERP Celulares'),
        'erp_version': getattr(settings, 'ERP_VERSION', ''),
    }


def modulos_context(request):
    """Expone `modulos_activos_codigos` (un `set` de códigos, ej.
    `{'inventario', 'ventas', 'caja'}`) a todos los templates, para que
    `templates/base.html` oculte del menú lateral las secciones cuyo
    módulo no esté activo para la empresa del usuario (Fase D, ver
    `core/modulos.py`). Vacío para usuarios sin empresa (anónimos o el
    Superadministrador de la plataforma)."""
    from core.modulos import modulos_activos_codigos as _obtener

    activos = _obtener(request)
    contexto = {'modulos_activos_codigos': activos}
    if getattr(request, 'empresa', None) and getattr(request, 'user', None) and request.user.is_authenticated:
        from accounts.accesos_rapidos import catalogo, seleccion

        disponibles = catalogo(request, activos)
        contexto['mostrar_accesos_rapidos'] = True
        contexto['accesos_rapidos'] = [
            disponibles[codigo] for codigo in seleccion(request.user) if codigo in disponibles
        ]
    return contexto

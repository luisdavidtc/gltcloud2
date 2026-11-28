from django.conf import settings

from .catalogo import MODULOS


def municipal_context(request):
    """Datos estáticos para el menú lateral (`templates/municipal/_sidebar.html`).

    No consulta la base de datos. Si el menú se muestra o no lo decide la
    plantilla con `municipal_vista_previa`, `modulos_activos_codigos`
    (ya provisto por core) y el privilegio `municipal.ver`.
    """
    return {
        'municipal_menu': MODULOS,
        'municipal_vista_previa': getattr(settings, 'MUNICIPAL_VISTA_PREVIA', False),
    }

"""
Context processor de la app company.

Inyecta la configuración de la empresa (tenant) actual (nombre comercial,
logo, colores) en todos los templates, para que el layout base (sidebar,
navbar) pueda usarla sin que cada vista tenga que consultarla manualmente.
"""

from django.db.utils import OperationalError, ProgrammingError

from .models import Company


def company_context(request):
    """Agrega `company_config` y `branding_config` al contexto de cada template.

    Usa `request.empresa` (resuelto por `tenants.middleware.EmpresaMiddleware`
    a partir del usuario logueado) para no mezclar la configuración de una
    empresa con la de otra. Si no hay empresa en la request (login,
    Superadministrador, o un visitante anónimo), no inyecta nada: cada
    template ya maneja `company_config`/`branding_config` vacíos con
    `|default:`.

    Se protege con try/except porque este processor se ejecuta en cada
    request, incluyendo antes de aplicar migraciones (por ejemplo, en un
    entorno recién clonado) donde la tabla `company_company` aún no existe.
    """
    empresa = getattr(request, 'empresa', None)
    if empresa is None:
        return {'company_config': None, 'branding_config': None}

    try:
        company = Company.para_empresa(empresa)
        branding = getattr(company, 'identidad_visual', None)
    except (OperationalError, ProgrammingError):
        company = None
        branding = None

    return {
        'company_config': company,
        'branding_config': branding,
    }

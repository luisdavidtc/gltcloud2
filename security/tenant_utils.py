"""
Resolución de la empresa (tenant) actual dentro de `security`.

Mismo patrón que el resto de apps del ERP (ver purchases/tenant_utils.py,
sales/tenant_utils.py, etc.): `EmpresaMiddleware` ya resuelve
`request.empresa` una sola vez por request, esta función solo lo expone
con un nombre consistente en toda la base de código.
"""


def obtener_empresa_actual(request):
    """Devuelve la Empresa (tenant) del usuario de este `request`, o
    `None` para el Superadministrador de la plataforma."""
    return getattr(request, 'empresa', None)

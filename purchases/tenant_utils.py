"""
Resolución de la empresa (tenant) actual dentro de `purchases`.

Mismo patrón que el resto de apps del ERP (ver sales/tenant_utils.py,
inventory/tenant_utils.py, etc.): `EmpresaMiddleware` ya resuelve
`request.empresa` una sola vez por request, esta función solo lo
expone con un nombre consistente en toda la base de código.
"""


def obtener_empresa_actual(request):
    """Devuelve la Empresa (tenant) a la que pertenecen los datos que debe
    ver el usuario de esta petición: `request.empresa`, resuelta por
    `EmpresaMiddleware` a partir del usuario logueado."""
    return request.empresa

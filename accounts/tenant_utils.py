"""
Resolución de la empresa (tenant) actual dentro de `accounts`.

Mismo patrón que el resto de apps del ERP (ver `clients.tenant_utils`
como referencia): `request.empresa` ya lo resuelve
`tenants.middleware.EmpresaMiddleware` una sola vez por request a
partir del usuario logueado, así que aquí solo se expone con el mismo
nombre de función que usan las demás apps.

Auditoría de aislamiento multiempresa: esta app (`accounts`, el módulo
de Usuarios) fue la única que quedó fuera de las Entregas 1-2 y de la
Fase D del plan multiempresa — sus vistas seguían usando
`CustomUser.objects.all()` sin filtrar por empresa. Este archivo cierra
ese hueco.
"""


def obtener_empresa_actual(request):
    """Devuelve la Empresa (tenant) a la que pertenecen los usuarios que
    debe ver el usuario de esta petición: `request.empresa`, resuelta
    por `EmpresaMiddleware` a partir del usuario logueado."""
    return request.empresa

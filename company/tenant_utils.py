"""
Resolución de la empresa (tenant) actual dentro de `company`.

Mismo patrón que el resto de apps del ERP (ver `clients.tenant_utils`
como referencia): `request.empresa` ya lo resuelve
`tenants.middleware.EmpresaMiddleware` una sola vez por request.

Auditoría de aislamiento multiempresa: `company.Company` era un
singleton global compartido por todas las empresas del sistema. Este
archivo, junto con el campo `Company.empresa` y `Company.para_empresa()`,
cierra ese hueco: cada empresa tiene ahora su propia configuración.
"""


def obtener_empresa_actual(request):
    """Devuelve la Empresa (tenant) cuya configuración debe verse/editarse
    en esta petición: `request.empresa`, resuelta por `EmpresaMiddleware`
    a partir del usuario logueado."""
    return request.empresa

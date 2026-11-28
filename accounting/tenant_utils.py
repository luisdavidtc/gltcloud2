"""
Resolución de la empresa (tenant) actual dentro de `accounting`.

Mismo patrón que el resto de apps del proyecto (ver
`reports/tenant_utils.py` o `purchases/tenant_utils.py`): la empresa ya
la resuelve una sola vez por request `tenants.middleware.EmpresaMiddleware`,
así que aquí solo se expone bajo el mismo nombre de función que usan
todas las vistas del ERP, para que la Fase 2 (que sí filtrará datos
contables por empresa) no tenga que cambiar nada de este archivo.
"""


def obtener_empresa_actual(request):
    """Devuelve la Empresa (tenant) a la que pertenecen los datos que debe
    ver el usuario de esta petición: `request.empresa`, resuelta por
    `EmpresaMiddleware` a partir del usuario logueado."""
    return request.empresa

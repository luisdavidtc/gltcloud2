"""
Resolución de la empresa (tenant) actual dentro de `cashregister`.

Fase D del plan GLT ERP Cloud (ver /tenants/PLAN_GLT_ERP_CLOUD.md y
/tenants/ENTREGA_FASE_D.md): ya existe el middleware multiempresa
(`tenants.middleware.EmpresaMiddleware`), que resuelve `request.empresa`
una sola vez por request a partir del usuario logueado. Esta función ya
no adivina la empresa (antes usaba `Empresa.objects.order_by('id').first()`,
ciega a quién había iniciado sesión) — ahora es un simple `return
request.empresa`.

Se deja esta función (en vez de borrarla y tocar cada vista que la
llama) a propósito: es el mismo `obtener_empresa_actual(request)` de
siempre, así que ninguna vista de esta app necesitó cambiar una sola
línea para pasar de la resolución temporal a la real del middleware.
"""


def obtener_empresa_actual(request):
    """Devuelve la Empresa (tenant) a la que pertenecen los datos que debe
    ver el usuario de esta petición: `request.empresa`, resuelta por
    `EmpresaMiddleware` a partir del usuario logueado."""
    return request.empresa

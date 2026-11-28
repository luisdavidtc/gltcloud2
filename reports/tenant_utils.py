"""
Resolución de la empresa (tenant) actual dentro de `reports`.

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

Fase M (ver /tenants/PLAN_CATALOGO_MAESTRO_MULTIEMPRESA.md, sección 3):
se agrega `obtener_empresas_filtradas`, que devuelve la LISTA de
empresas que un reporte debe incluir según `?empresa=<id|todas>` en la
querystring — siempre acotada a `request.user.empresas_accesibles`,
nunca a `Empresa.objects.all()` sin filtrar (ver sección 9, Seguridad,
del plan: un intento de pedir una empresa fuera de lo permitido nunca
se ignora silenciosamente hacia "todas", cae al comportamiento por
defecto de una sola empresa).
"""


def obtener_empresa_actual(request):
    """Devuelve la Empresa (tenant) a la que pertenecen los datos que debe
    ver el usuario de esta petición: `request.empresa`, resuelta por
    `EmpresaMiddleware` a partir de la empresa activa en sesión."""
    return request.empresa


def obtener_empresas_filtradas(request):
    """Devuelve la lista de empresas a incluir en un reporte:

    - Sin parámetro `empresa` en la URL: solo `[request.empresa]` (la
      empresa activa) — comportamiento idéntico al que existía antes
      de la Fase M.
    - `?empresa=todas`: todas las `request.user.empresas_accesibles`.
    - `?empresa=<id>`: esa empresa puntual, solo si está dentro de
      `empresas_accesibles` (si no, se ignora el parámetro y se cae al
      comportamiento por defecto — nunca se filtra por una empresa
      fuera del acceso del usuario, ni tampoco se abre a "todas" por
      error).
    """
    accesibles = request.user.empresas_accesibles
    parametro = request.GET.get('empresa', '').strip()

    if parametro == 'todas':
        return list(accesibles)

    if parametro:
        empresa = accesibles.filter(pk=parametro).first()
        if empresa is not None:
            return [empresa]

    return [request.empresa]

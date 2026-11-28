"""
Context processor de la app cashregister.

Expone `sesion_caja_activa` (la CashSession abierta del usuario actual,
o None) a todos los templates, para pintar el estado inicial del ítem
"Caja" del sidebar sin necesidad de una llamada AJAX extra en cada
carga de página. El estado "en vivo" (justo después de abrir una caja
sin recargar) lo actualiza static/js/cash_register.js con la respuesta
del propio POST de apertura.

Auditoría de arquitectura multiempresa: se agregó el filtro por
`empresa` además de `usuario` (defensa en profundidad — `usuario` ya
acotaba correctamente hoy, porque cada usuario pertenece a una sola
empresa, pero filtrar también por empresa explícita es consistente con
el resto del sistema y evita depender solo de esa suposición).
"""


def cash_context(request):
    if not request.user.is_authenticated:
        return {}
    from .services import caja_abierta_de
    from .tenant_utils import obtener_empresa_actual

    empresa = obtener_empresa_actual(request)
    sesion = caja_abierta_de(request.user, empresa)
    return {'sesion_caja_activa': sesion}

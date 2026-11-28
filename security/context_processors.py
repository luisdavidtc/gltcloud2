from .privilegios import es_dueno


def privilegios_context(request):
    """`es_dueno_actual`: True si el usuario es el Dueño (o Superadmin)."""
    return {'es_dueno_actual': es_dueno(request)}

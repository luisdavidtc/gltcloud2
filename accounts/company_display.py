"""Helper mínimo para mostrar el nombre de la empresa (tenant) actual
en lugares que no necesitan más que eso (ej. encabezado del PDF de
códigos de recuperación en `accounts/twofactor_pdf.py`)."""


def nombre_empresa_actual(request):
    empresa = getattr(request, 'empresa', None)
    return empresa.nombre_comercial if empresa else ''

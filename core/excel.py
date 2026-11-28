"""
Exportación de listados a Excel (.xlsx), compartida por Proveedores,
Compras y Cotizaciones.
"""

from django.http import HttpResponse
from openpyxl import Workbook
from openpyxl.utils import get_column_letter


def exportar_a_excel(nombre_archivo, encabezados, filas, nombre_hoja='Datos'):
    """Genera un HttpResponse con un archivo .xlsx descargable.

    - nombre_archivo: nombre del archivo sin extensión (ej. 'proveedores')
    - encabezados: lista de strings para la primera fila
    - filas: iterable de listas/tuplas con los valores de cada fila
    - nombre_hoja: nombre de la pestaña

    Uso típico en una vista de listado:
        return exportar_a_excel(
            'proveedores',
            ['Razón social', 'NIT', 'Ciudad', 'Estado'],
            [[p.razon_social, p.nit, p.ciudad, p.get_estado_display()] for p in proveedores],
        )
    """
    libro = Workbook()
    hoja = libro.active
    hoja.title = nombre_hoja

    hoja.append(list(encabezados))
    for celda in hoja[1]:
        celda.font = celda.font.copy(bold=True)

    for fila in filas:
        hoja.append(list(fila))

    for idx, encabezado in enumerate(encabezados, start=1):
        ancho = max(12, len(str(encabezado)) + 2)
        hoja.column_dimensions[get_column_letter(idx)].width = ancho

    respuesta = HttpResponse(
        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    )
    respuesta['Content-Disposition'] = f'attachment; filename="{nombre_archivo}.xlsx"'
    libro.save(respuesta)
    return respuesta

"""Exporta las mismas consultas que se muestran en libros y estados."""

from decimal import Decimal
from io import BytesIO
from xml.sax.saxutils import escape

from django.http import HttpResponse
from openpyxl import Workbook

from company.utils import obtener_configuracion_empresa
from reports.pdf import generar_pdf_reporte


def tabla_reporte(clave, datos):
    if clave == 'diario-general':
        return (
            ('Fecha', 'Asiento', 'Cuenta', 'Concepto', 'Débito', 'Crédito'),
            [(l.asiento.fecha.isoformat(), l.asiento.numero_completo, l.cuenta.codigo,
              l.descripcion or l.asiento.concepto, l.debito, l.credito) for l in datos['lineas']],
            [('Débitos', datos['total_debito']), ('Créditos', datos['total_credito'])],
        )
    if clave == 'libro-mayor':
        campos = ('codigo', 'nombre', 'naturaleza', 'inicial', 'debito', 'credito', 'final')
        return (
            ('Código', 'Cuenta', 'Naturaleza', 'Saldo inicial', 'Débito', 'Crédito', 'Saldo final'),
            [tuple(fila[campo] for campo in campos) for fila in datos['cuentas']],
            [],
        )
    if clave == 'movimientos-cuenta':
        return (
            ('Fecha', 'Asiento', 'Concepto', 'Débito', 'Crédito', 'Saldo'),
            [(m['asiento'].fecha.isoformat(), m['asiento'].numero_completo,
              m['linea'].descripcion or m['asiento'].concepto, m['debito'], m['credito'], m['saldo'])
             for m in datos['movimientos']],
            [('Saldo anterior', datos['saldo_anterior']), ('Saldo final', datos['saldo_final'])],
        )
    if clave == 'balance-prueba':
        campos = ('codigo', 'nombre', 'debito', 'credito', 'saldo_debito', 'saldo_credito')
        return (
            ('Código', 'Cuenta', 'Débito', 'Crédito', 'Saldo débito', 'Saldo crédito'),
            [tuple(r[campo] for campo in campos) for r in datos['filas']],
            [('Débitos', datos['total_debito']), ('Créditos', datos['total_credito'])],
        )
    if clave == 'balance-general':
        grupos = (('Activos', 'activos'), ('Pasivos', 'pasivos'), ('Patrimonio', 'patrimonio'))
        resumen = [('Resultado del ejercicio', datos['utilidad_ejercicio']),
                   ('Total activo', datos['total_activo']),
                   ('Total pasivo y patrimonio', datos['total_pasivo_patrimonio'])]
    else:
        grupos = (('Ingresos', 'ingresos'), ('Costos', 'costos'), ('Gastos', 'gastos'))
        resumen = [('Utilidad bruta', datos['utilidad_bruta']), ('Utilidad neta', datos['utilidad_neta'])]
    return (
        ('Grupo', 'Código', 'Cuenta', 'Saldo'),
        [(titulo, r['codigo'], r['nombre'], r['saldo']) for titulo, grupo in grupos for r in datos[grupo]],
        resumen,
    )


def exportar_reporte(request, empresa, clave, titulo, datos, *, desde=None, hasta=None):
    formato = request.GET.get('exportar')
    if formato not in ('pdf', 'xlsx'):
        return None
    columnas, filas, resumen = tabla_reporte(clave, datos)
    filtros = [f'{etiqueta}: {valor}' for etiqueta, valor in (
        ('Desde', desde), ('Hasta', hasta), ('Búsqueda', request.GET.get('q')),
    ) if valor]
    if formato == 'pdf':
        return generar_pdf_reporte(
            titulo, obtener_configuracion_empresa(empresa), columnas,
            [[f'{valor:,.2f}' if isinstance(valor, Decimal) else str(valor) for valor in fila] for fila in filas],
            clave, filtros_aplicados=[escape(filtro) for filtro in filtros],
            resumen=[(nombre, f'{valor:,.2f}') for nombre, valor in resumen], apaisado=True,
        )
    libro = Workbook()
    hoja = libro.active
    hoja.title = 'Movimientos'
    hoja.append(columnas)
    for fila in filas:
        hoja.append(fila)
        for celda in hoja[hoja.max_row]:
            if isinstance(celda.value, str):
                celda.data_type = 's'
    hoja.freeze_panes = 'A2'
    hoja.auto_filter.ref = hoja.dimensions
    detalle = libro.create_sheet('Resumen')
    detalle.append([titulo])
    for filtro in filtros:
        detalle.append([filtro])
    for fila in resumen:
        detalle.append(fila)
    buffer = BytesIO()
    libro.save(buffer)
    respuesta = HttpResponse(buffer.getvalue(), content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    respuesta['Content-Disposition'] = f'attachment; filename="{clave}.xlsx"'
    return respuesta

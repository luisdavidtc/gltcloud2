"""
Datos de DEMOSTRACIÓN para las pantallas de Gestión Municipal.

Python puro (sin Django, sin base de datos): genera filas ficticias de forma
determinista a partir de la definición de columnas de cada sección
(ver `catalogo.py`). Nada de lo que produce este módulo se guarda ni se
lee de ninguna tabla; cuando exista la lógica real, la vista dejará de
llamar a `generar_filas()` y consultará el backend.
"""

from datetime import date, timedelta

MESES = ('ene', 'feb', 'mar', 'abr', 'may', 'jun', 'jul', 'ago', 'sep', 'oct', 'nov', 'dic')

# Palabra clave del estado -> clase de color de Bootstrap. Lo que no figure
# aquí se muestra en gris ("secondary").
_COLORES_ESTADO = {
    'success': (
        'aprobad', 'activ', 'vigente', 'cerrad', 'pagad', 'resuelt', 'concilia', 'completad',
        'publicad', 'ejecutad', 'cumplid', 'favorable', 'en rango', 'disponible', 'al día',
        'recibid', 'asignad', 'operativ', 'contabilizad', 'cobrad', 'liquidad', 'finalizad',
    ),
    'warning': (
        'revisión', 'pendiente', 'proceso', 'trámite', 'borrador', 'curso', 'programad', 'abierto',
        'observación', 'ejecución', 'alerta', 'parcial', 'cotizand', 'emitid', 'por confirmar', 'compartida',
    ),
    'danger': (
        'no aprobad', 'inactiv', 'rechazad', 'vencid', 'anulad', 'moroso', 'crítico', 'desfavorable', 'sobre ejecución',
        'dado de baja', 'suspendid', 'incumplid', 'paralizad',
    ),
    'info': ('planificad', 'municipal', 'nuevo', 'registrad'),
}


def clase_estado(texto):
    t = (texto or '').lower()
    # Se evalúa de "peor" a "mejor" para que 'No aprobado' no salga verde.
    for color in ('danger', 'warning', 'success', 'info'):
        if any(clave in t for clave in _COLORES_ESTADO[color]):
            return color
    return 'secondary'


def formato_bs(valor):
    """1234567.8 -> 'Bs. 1.234.567,80' (formato es-VE; sin depender de locale)."""
    texto = f'{valor:,.2f}'.replace(',', 'X').replace('.', ',').replace('X', '.')
    return f'Bs. {texto}'


def formato_fecha(d):
    return f'{d.day:02d}/{d.month:02d}/{d.year}'


def _semilla(slug):
    # hash() de str cambia entre ejecuciones; esto es estable.
    return sum((i + 1) * ord(c) for i, c in enumerate(slug))


_MONTOS = (
    1250000.00, 480750.50, 2310000.00, 96400.25, 735200.00, 158900.75,
    3890000.00, 52300.00, 912600.40, 274150.10, 1675000.00, 63800.90,
)
_PORCENTAJES = (92.4, 67.8, 100.0, 45.2, 78.9, 33.5, 85.0, 58.3)
_NUMEROS = (12, 48, 7, 126, 33, 85, 19, 240)


def _valor(col, i, sem, sufijo_cod):
    """Devuelve (texto_visible, clase_css_de_celda, tipo) para la fila i."""
    etiqueta, tipo, arg = col
    k = i + sem
    if tipo == 'cod':
        return f'{arg}-2026-{i + 1:04d}', 'fw-semibold text-nowrap', tipo
    if tipo in ('txt', 'sel'):
        muestras = arg or ['—']
        # El salto 'sem % 3 + 1' evita que todas las columnas de texto
        # recorran sus muestras en el mismo orden.
        return muestras[(i * (sem % 3 + 1) + sem) % len(muestras)], '', tipo
    if tipo == 'estado':
        return arg[(i + sem // 2) % len(arg)], '', tipo
    if tipo == 'fecha':
        d = date(2026, 1, 12) + timedelta(days=(k * 17) % 270)
        return formato_fecha(d), 'text-nowrap', tipo
    if tipo == 'monto':
        return formato_bs(_MONTOS[k % len(_MONTOS)]), 'text-end text-nowrap', tipo
    if tipo == 'pct':
        return f'{_PORCENTAJES[k % len(_PORCENTAJES)]:.1f} %'.replace('.', ','), 'text-end text-nowrap', tipo
    if tipo == 'num':
        return str(_NUMEROS[k % len(_NUMEROS)]), 'text-end', tipo
    return '—', '', tipo


def generar_filas(slug, columnas, cantidad=6):
    """Filas de muestra: lista de dicts {'celdas': [...], 'texto': '...'}.

    `texto` es el contenido de la fila en minúsculas, usado por el buscador
    del navegador (filtra únicamente estas filas de muestra).
    """
    sem = _semilla(slug)
    filas = []
    for i in range(cantidad):
        celdas = []
        for col in columnas:
            valor, clase, tipo = _valor(col, i, sem, '')
            celdas.append({
                'v': valor,
                'clase': clase,
                'tipo': tipo,
                'color': clase_estado(valor) if tipo == 'estado' else '',
            })
        filas.append({'celdas': celdas, 'texto': ' '.join(c['v'] for c in celdas).lower()})
    return filas


def _suma_montos(filas, idx):
    total = 0.0
    for f in filas:
        bruto = f['celdas'][idx]['v'].replace('Bs. ', '').replace('.', '').replace(',', '.')
        total += float(bruto)
    return total


def generar_kpis(columnas, filas):
    """Tarjetas de resumen derivadas de la propia tabla de muestra."""
    kpis = [{'etiqueta': 'Registros de muestra', 'valor': str(len(filas)), 'icono': 'bi-collection', 'color': '#2B6CF6'}]
    idx_estado = next((i for i, c in enumerate(columnas) if c[1] == 'estado'), None)
    if idx_estado is not None:
        conteo = {}
        for f in filas:
            v = f['celdas'][idx_estado]['v']
            conteo[v] = conteo.get(v, 0) + 1
        for valor, n in sorted(conteo.items(), key=lambda x: -x[1])[:2]:
            color = {'success': '#16a34a', 'warning': '#d97706', 'danger': '#dc2626',
                     'info': '#0284c7', 'secondary': '#64748B'}[clase_estado(valor)]
            kpis.append({'etiqueta': valor, 'valor': str(n), 'icono': 'bi-tag', 'color': color})
    idx_monto = next((i for i, c in enumerate(columnas) if c[1] == 'monto'), None)
    if idx_monto is not None:
        kpis.append({
            'etiqueta': f'Total {columnas[idx_monto][0].lower()} (muestra)',
            'valor': formato_bs(_suma_montos(filas, idx_monto)),
            'icono': 'bi-cash-stack', 'color': '#0FB9B1',
        })
    return kpis[:4]


def campos_formulario(columnas):
    """Campos del formulario visual (crear/editar) a partir de las columnas."""
    campos = []
    for etiqueta, tipo, arg in columnas:
        if tipo == 'cod':
            campos.append({'etiqueta': etiqueta, 'tipo': 'auto', 'opciones': [], 'ancho': 'col-md-6'})
        elif tipo in ('sel', 'estado'):
            campos.append({'etiqueta': etiqueta, 'tipo': 'select', 'opciones': list(arg), 'ancho': 'col-md-6'})
        elif tipo == 'fecha':
            campos.append({'etiqueta': etiqueta, 'tipo': 'date', 'opciones': [], 'ancho': 'col-md-6'})
        elif tipo in ('monto', 'num', 'pct'):
            campos.append({'etiqueta': etiqueta, 'tipo': 'number', 'opciones': [], 'ancho': 'col-md-6'})
        else:
            campos.append({'etiqueta': etiqueta, 'tipo': 'text', 'opciones': [], 'ancho': 'col-md-6'})
    campos.append({'etiqueta': 'Observaciones', 'tipo': 'textarea', 'opciones': [], 'ancho': 'col-12'})
    return campos


def filtros(columnas):
    """Filtros desplegables (columnas 'sel' y 'estado'), máximo 3."""
    out = []
    for idx, (etiqueta, tipo, arg) in enumerate(columnas):
        if tipo in ('sel', 'estado') and arg:
            out.append({'etiqueta': etiqueta, 'idx': idx, 'opciones': list(arg)})
    return out[:3]

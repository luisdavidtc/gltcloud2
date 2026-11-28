"""Datos de muestra del Dashboard general (sin Django). Todo es ficticio."""

from .demo import formato_bs

KPIS = [
    {'etiqueta': 'Presupuesto vigente (demo)', 'valor': formato_bs(48250000), 'icono': 'bi-piggy-bank', 'color': '#2B6CF6'},
    {'etiqueta': 'Recaudado en el año (demo)', 'valor': formato_bs(18730000), 'icono': 'bi-cash-coin', 'color': '#0FB9B1'},
    {'etiqueta': 'Ejecución presupuestaria (demo)', 'valor': '61,4 %', 'icono': 'bi-bar-chart-steps', 'color': '#d97706'},
    {'etiqueta': 'Casos ciudadanos abiertos (demo)', 'valor': '37', 'icono': 'bi-headset', 'color': '#7c3aed'},
]
RECAUDACION = [
    ('Inmuebles urbanos', 78), ('Actividad económica', 64), ('Propaganda comercial', 41),
    ('Vehículos', 55), ('Tasas administrativas', 88),
]
PRESUPUESTO = [
    ('Personal', 72), ('Bienes y servicios', 49), ('Obras públicas', 35), ('Servicios básicos', 66),
]
ACTIVIDAD = [
    ('Hoy, 09:40', 'Orden de pago preparada', 'Tesorería'),
    ('Hoy, 08:15', 'Avance de obra cargado', 'Obras públicas'),
    ('Ayer, 16:20', 'Solicitud de compra creada', 'Compras'),
    ('Ayer, 11:05', 'Contribuyente inscrito', 'Tributos'),
]
ALERTAS = [
    ('Revisar conciliación bancaria del mes', 'Media', 'warning'),
    ('Reclamos con respuesta vencida', 'Alta', 'danger'),
    ('Aprobar modificación presupuestaria', 'Media', 'warning'),
    ('Actualizar fichas catastrales', 'Baja', 'secondary'),
]

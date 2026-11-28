"""Formato compartido por las vistas de reportes (texto para PDF/ticket
y Excel), para no repetir el mismo `f'{simbolo}{valor:,.0f}'` en cada
vista. Sigue el mismo criterio que `cashregister/pdf.py::_moneda`.
"""


def moneda(config, valor):
    simbolo = config['empresa'].simbolo_moneda or '$'
    return f'{simbolo}{(valor or 0):,.0f}'.replace(',', '.')


def numero(valor):
    """Convierte Decimal/None a float, seguro para escribir en Excel."""
    return float(valor) if valor is not None else 0.0

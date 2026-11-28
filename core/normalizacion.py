import re

ABREVIATURAS_COLOMBIANAS = {
    'AVENIDA CARRERA': 'AK', 'AVENIDA CALLE': 'AC', 'CARRERA': 'CR',
    'CALLE': 'CL', 'AVENIDA': 'AV', 'TRANSVERSAL': 'TV', 'DIAGONAL': 'DG',
    'APARTAMENTO': 'AP', 'INTERIOR': 'IN', 'BLOQUE': 'BL', 'TORRE': 'TO',
    'MANZANA': 'MZ', 'KILÓMETRO': 'KM', 'KILOMETRO': 'KM', 'EDIFICIO': 'ED',
}
_TERMINOS = re.compile(r'\b(?:' + '|'.join(ABREVIATURAS_COLOMBIANAS) + r')\b')


def normalizar_texto(valor):
    return ' '.join(valor.split()).upper()


def normalizar_direccion_colombiana(valor):
    return _TERMINOS.sub(
        lambda termino: ABREVIATURAS_COLOMBIANAS[termino.group()],
        normalizar_texto(valor),
    )

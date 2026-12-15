from decimal import Decimal, ROUND_HALF_UP

from inventory.models import TipoIVA

from .models import FichaInsumo
from .recetas import CENTAVO, calcular_captura, validar_grafo


def impuesto_producto(producto):
    if producto.tipo_iva_venta == TipoIVA.GRAVADO:
        return 'IVA', producto.impuesto_venta_porcentaje
    return producto.get_tipo_iva_venta_display(), Decimal(0)


def catalogo_receta(productos):
    resultado = {}
    for pe in productos.select_related('producto__categoria'):
        producto = pe.producto
        impuesto, tasa = impuesto_producto(producto)
        resultado[pe.pk] = {
            'categoria': producto.categoria.nombre,
            'impuesto': impuesto,
            'tasa': str(tasa),
            'unidad': producto.get_unidad_medida_display(),
        }
    return resultado


def cotizar_receta(empresa, campos, lineas, margen):
    producto = campos['producto']
    ingredientes = {linea['ingrediente'].pk: linea['ingrediente'] for linea in lineas}
    densidades = dict(FichaInsumo.objects.filter(producto_empresa_id__in=ingredientes)
                     .values_list('producto_empresa_id', 'densidad_g_ml'))
    validar_grafo(empresa, producto.pk, ingredientes)
    _, total, subtotales = calcular_captura(lineas, ingredientes, densidades)

    porcion = total / campos['porciones']
    impuesto, tasa = impuesto_producto(producto.producto)
    base = porcion / (1 - margen / 100)
    tributo = base * tasa / 100
    precio_neto = producto.precio_venta / (1 + tasa / 100)
    food_cost = (porcion / precio_neto * 100) if precio_neto > 0 else None
    bruto = campos.get('rendimiento_bruto')
    neto = campos.get('rendimiento_neto')
    rendimiento = neto / bruto * 100 if bruto and neto and neto <= bruto else None

    def mostrar(valor):
        return str(valor.quantize(CENTAVO, rounding=ROUND_HALF_UP))

    return {
        'total': mostrar(total), 'porcion': mostrar(porcion),
        'food_cost': mostrar(food_cost) if food_cost is not None else None,
        'base': mostrar(base), 'tributo': mostrar(tributo), 'sugerido': mostrar(base + tributo),
        'impuesto': impuesto, 'tasa': mostrar(tasa), 'margen': str(margen),
        'rendimiento': mostrar(rendimiento) if rendimiento is not None else None,
        'lineas': [
            {'costo': mostrar(costo), 'porcentaje': mostrar(costo / total * 100 if total else Decimal(0))}
            for costo in subtotales
        ],
    }

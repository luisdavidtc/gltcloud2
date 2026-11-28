"""Proveedores de pago en línea de la tienda. Hoy: Wompi (Colombia).

Cada proveedor expone el mismo contrato (`ambiente_de`, `url_checkout`,
`verificar_evento`, `consultar_transaccion`, `estado_interno`) para poder
agregar otros (ePayco, Mercado Pago…) sin tocar pedidos ni vistas."""

from . import wompi

PROVEEDORES = {'wompi': wompi}


def proveedor(codigo):
    return PROVEEDORES.get(codigo)

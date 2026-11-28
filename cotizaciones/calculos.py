from decimal import Decimal, ROUND_HALF_UP
CENTAVO = Decimal('0.01')
def dinero(valor):
    return Decimal(valor).quantize(CENTAVO, rounding=ROUND_HALF_UP)
def calcular(lineas, porcentaje):
    porcentaje = Decimal(porcentaje)
    if not porcentaje.is_finite() or not 0 <= porcentaje <= 100:
        raise ValueError('Descuento inválido.')
    subtotal = Decimal('0')
    iva_bruto = Decimal('0')
    for cantidad, precio, tasa in lineas:
        precio, tasa = Decimal(precio), Decimal(tasa)
        if not precio.is_finite() or not tasa.is_finite() or cantidad < 1 or precio < 0 or tasa < 0:
            raise ValueError('Línea inválida.')
        importe = dinero(precio * cantidad)
        subtotal += importe
        iva_bruto += importe - dinero(importe / (1 + tasa / 100))
    descuento = dinero(subtotal * porcentaje / 100)
    total = dinero(subtotal - descuento)
    factor = total / subtotal if subtotal else Decimal('1')
    return dict(subtotal=dinero(subtotal), descuento=descuento, total=total, iva=dinero(iva_bruto * factor))

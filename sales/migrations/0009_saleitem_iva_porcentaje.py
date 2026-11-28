from decimal import Decimal

from django.db import migrations, models


def backfill_iva_porcentaje(apps, schema_editor):
    """Ventas ya facturadas: se quedan con iva_porcentaje=0 en sus ítems
    (no se puede reconstruir con certeza qué tarifa tenía cada producto
    en el momento de la venta). Sus totales no cambian: como el IVA
    nunca se sumaba aparte del precio, el `total` histórico sigue siendo
    exactamente el mismo; solo el desglose informativo (`Sale.iva_valor`)
    de ventas viejas queda en 0 hasta que se vuelvan a recalcular."""
    pass


class Migration(migrations.Migration):
    """IVA incluido en el precio de venta (mejora funcional del POS).

    Antes, `Sale.recalcular()` sumaba el IVA aparte sobre la base
    gravable (comportamiento incorrecto para Colombia, donde el precio
    de venta ya incluye el IVA). Ahora cada `SaleItem` guarda su propio
    `iva_porcentaje` (copia histórica de
    `Product.impuesto_venta_porcentaje`, 0 si el producto es Excluido o
    Exento) para poder desglosar la base gravable hacia ADENTRO del
    precio ya cargado, sin sumarlo nunca al total. Ver `sales/models.py`
    (`SaleItem.base_gravable`, `SaleItem.iva_valor`, `Sale.recalcular`).
    """

    dependencies = [
        ('sales', '0008_sale_sesion_caja'),
    ]

    operations = [
        migrations.AddField(
            model_name='saleitem',
            name='iva_porcentaje',
            field=models.DecimalField(
                'IVA (%) del producto', max_digits=5, decimal_places=2, default=Decimal('0'),
                help_text=(
                    'Copia histórica de Product.impuesto_venta_porcentaje tomada al '
                    'agregar el ítem a la venta (0 si el producto era Excluido o '
                    'Exento). `precio_unitario` YA incluye este IVA: nunca se suma '
                    'aparte, solo se usa para desglosar la base gravable hacia '
                    'adentro del precio (ver `base_gravable` e `iva_valor`).'
                ),
            ),
        ),
        migrations.RunPython(backfill_iva_porcentaje, migrations.RunPython.noop),
    ]

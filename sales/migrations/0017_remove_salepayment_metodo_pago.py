from django.db import migrations


class Migration(migrations.Migration):
    """Paso 3 de 4: retira el viejo `SalePayment.metodo_pago` (texto
    fijo, `Sale.MetodoPago.choices`) ahora que todas las filas ya tienen
    su equivalente en `metodo_pago_fk` (ver migración 0016). El nombre
    definitivo se restaura en el paso 4 (`RenameField`, migración
    0018)."""

    dependencies = [
        ('sales', '0016_backfill_salepayment_metodo_pago_fk'),
    ]

    operations = [
        migrations.RemoveField(
            model_name='salepayment',
            name='metodo_pago',
        ),
    ]

from django.db import migrations, models


class Migration(migrations.Migration):
    """Agrega 'Pago mixto' a los métodos de pago de Sale, como resumen
    para ventas pagadas con 2 o más métodos (ver sales.models.SalePayment,
    agregado en la migración 0013)."""

    dependencies = [
        ('sales', '0011_merge_20260806_2106'),
    ]

    operations = [
        migrations.AlterField(
            model_name='sale',
            name='metodo_pago',
            field=models.CharField(
                choices=[
                    ('efectivo', 'Efectivo'), ('tarjeta_debito', 'Tarjeta Débito'),
                    ('tarjeta_credito', 'Tarjeta Crédito'), ('transferencia', 'Transferencia Bancaria'),
                    ('nequi', 'Nequi'), ('daviplata', 'Daviplata'), ('credito', 'Crédito'),
                    ('mixto', 'Pago mixto'),
                ],
                db_index=True, default='efectivo', max_length=20,
                help_text='Forma en la que el cliente pagó la factura.', verbose_name='Método de pago',
            ),
        ),
    ]

import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    """Crea SalePayment: líneas de pago de una venta (1 a 3 por venta,
    ver docstring del modelo). Migración puramente aditiva -no toca
    `Sale` ni datos existentes-; el backfill para ventas ya creadas va
    en la migración 0014, por separado."""

    dependencies = [
        ('sales', '0012_alter_sale_metodo_pago_mixto'),
    ]

    operations = [
        migrations.CreateModel(
            name='SalePayment',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                (
                    'metodo_pago',
                    models.CharField(
                        choices=[
                            ('efectivo', 'Efectivo'), ('tarjeta_debito', 'Tarjeta Débito'),
                            ('tarjeta_credito', 'Tarjeta Crédito'), ('transferencia', 'Transferencia Bancaria'),
                            ('nequi', 'Nequi'), ('daviplata', 'Daviplata'), ('credito', 'Crédito'),
                            ('mixto', 'Pago mixto'),
                        ],
                        help_text='Nunca debe ser "Pago mixto": ese valor es solo un resumen a nivel de Sale.',
                        max_length=20, verbose_name='Método de pago',
                    ),
                ),
                ('valor', models.DecimalField(decimal_places=2, max_digits=14, verbose_name='Valor')),
                (
                    'venta',
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE, related_name='pagos',
                        to='sales.sale', verbose_name='Venta',
                    ),
                ),
            ],
            options={
                'verbose_name': 'Pago de venta',
                'verbose_name_plural': 'Pagos de venta',
                'ordering': ['id'],
            },
        ),
    ]

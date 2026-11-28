from django.db import migrations, models


class Migration(migrations.Migration):
    """Agrega 'Crédito' a los métodos de pago de Sale (modal de Confirmar
    Venta): valida cupo disponible contra `Client.limite_credito` /
    `saldo_utilizado` (ver sales.views.sale_create y sale_void)."""

    dependencies = [
        ('sales', '0009_saleitem_iva_porcentaje'),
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
                ],
                db_index=True, default='efectivo', max_length=20,
                help_text='Forma en la que el cliente pagó la factura.', verbose_name='Método de pago',
            ),
        ),
    ]

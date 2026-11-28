from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('company', '0003_salessettings_mostrar_desglose_servicio_tecnico'),
    ]

    operations = [
        migrations.AlterField(
            model_name='printsettings',
            name='mostrar_qr',
            field=models.BooleanField(
                default=False,
                verbose_name='Mostrar QR en factura de venta',
                help_text=(
                    'Aplica solo al comprobante de venta. En la orden de servicio '
                    'técnico el QR de consulta (estado y fotos) siempre se muestra, '
                    'porque ahí no es decorativo: es la forma en que el cliente '
                    'hace seguimiento a su reparación.'
                ),
            ),
        ),
    ]

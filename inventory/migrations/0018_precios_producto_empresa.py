from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('inventory', '0017_notas_de_venta')]

    operations = [
        migrations.AddField(
            model_name='productoempresa',
            name='precio_detal',
            field=models.DecimalField('Precio detal', max_digits=12, decimal_places=2, null=True, blank=True),
        ),
        migrations.AddField(
            model_name='productoempresa',
            name='precio_mayorista',
            field=models.DecimalField('Precio mayorista', max_digits=12, decimal_places=2, null=True, blank=True),
        ),
        migrations.AddField(
            model_name='productoempresa',
            name='precio_personalizado',
            field=models.DecimalField('Precio personalizado', max_digits=12, decimal_places=2, null=True, blank=True),
        ),
    ]

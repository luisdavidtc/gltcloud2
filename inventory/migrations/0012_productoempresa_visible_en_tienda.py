from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('inventory', '0011_conteo_fisico'),
    ]

    operations = [
        migrations.AddField(
            model_name='productoempresa',
            name='visible_en_tienda',
            field=models.BooleanField(
                db_index=True, default=False,
                help_text=(
                    'Si está activo, el producto puede aparecer en el catálogo público de '
                    'la tienda online de esta empresa (siempre que tenga precio de venta '
                    'y existencias). No afecta al inventario ni al POS.'
                ),
                verbose_name='Visible en tienda online',
            ),
        ),
    ]

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('tienda', '0004_pagos_en_linea'),
    ]

    operations = [
        migrations.AddField(
            model_name='tiendaconfig',
            name='dominio',
            field=models.CharField(blank=True, help_text='Reservado: todavía no está activo. Se usará cuando la tienda se publique en un dominio propio.', max_length=253, null=True, unique=True, verbose_name='Dominio propio'),
        ),
    ]

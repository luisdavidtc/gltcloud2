from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('clients', '0009_backfill_disponibilidad_clientes_nuevos'),
    ]

    operations = [
        migrations.AddField(
            model_name='client',
            name='huella_dactilar_id',
            field=models.CharField(
                blank=True,
                help_text=(
                    'Reservado para futuras integraciones biométricas (lector de huella). '
                    'No se captura todavía desde la interfaz.'
                ),
                max_length=120,
                verbose_name='ID de huella dactilar',
            ),
        ),
    ]

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('cashregister', '0012_horario_caja_configurada')]

    operations = [
        migrations.AddField(
            model_name='arqueoparcial',
            name='pagos_registrados',
            field=models.JSONField(blank=True, default=list),
        ),
    ]

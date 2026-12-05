from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('company', '0018_interruptores_contabilidad')]

    operations = [
        migrations.AddField(
            model_name='company',
            name='preferencias_notificaciones',
            field=models.JSONField(blank=True, default=dict),
        ),
    ]

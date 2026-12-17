import gastronomia.models
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ('gastronomia', '0010_menu_digital_qr'),
    ]

    operations = [
        migrations.AddField(
            model_name='platomenu',
            name='descripcion',
            field=models.TextField(blank=True, max_length=1000),
        ),
        migrations.AddField(
            model_name='platomenu',
            name='imagen',
            field=models.ImageField(blank=True, null=True, upload_to=gastronomia.models.ruta_imagen_carta),
        ),
        migrations.AddField(
            model_name='platomenu',
            name='opciones',
            field=models.TextField(blank=True, help_text='Opciones o adicionales que el cliente puede solicitar, separados por comas.', max_length=500),
        ),
    ]

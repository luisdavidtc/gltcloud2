from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('company', '0015_printsettings_auto_imprimir_pos_and_more')]

    operations = [
        migrations.AddField(
            model_name='company',
            name='representante_legal',
            field=models.CharField(blank=True, max_length=150, verbose_name='Representante legal'),
        ),
    ]

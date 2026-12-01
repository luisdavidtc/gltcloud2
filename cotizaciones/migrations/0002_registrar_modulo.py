from django.db import migrations


def registrar_cotizaciones(apps, schema_editor):
    Modulo = apps.get_model('platform_admin', 'Modulo')
    Modulo.objects.using(schema_editor.connection.alias).get_or_create(
        codigo='cotizaciones',
        defaults={
            'nombre': 'Cotizaciones',
            'icono': 'bi-file-earmark-text',
            'orden': 35,
        },
    )


class Migration(migrations.Migration):
    dependencies = [
        ('cotizaciones', '0001_initial'),
        ('platform_admin', '0008_modulo_nomina'),
    ]
    operations = [migrations.RunPython(registrar_cotizaciones, migrations.RunPython.noop)]

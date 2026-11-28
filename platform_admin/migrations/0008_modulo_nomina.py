from django.db import migrations


def crear_modulo_nomina(apps, schema_editor):
    Modulo = apps.get_model('platform_admin', 'Modulo')
    Modulo.objects.using(schema_editor.connection.alias).get_or_create(
        codigo='nomina',
        defaults={
            'nombre': 'Nómina',
            'descripcion': 'Empleados, anticipos y liquidaciones de nómina.',
            'icono': 'bi-people-fill',
            'orden': 16,
        },
    )


class Migration(migrations.Migration):
    dependencies = [('platform_admin', '0007_modulo_domicilios_glt')]
    operations = [migrations.RunPython(crear_modulo_nomina, migrations.RunPython.noop)]

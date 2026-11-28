from django.db import migrations


def crear_modulo(apps, schema_editor):
    Modulo = apps.get_model('platform_admin', 'Modulo')
    Modulo.objects.using(schema_editor.connection.alias).get_or_create(
        codigo='domicilios_glt',
        defaults={
            'nombre': 'Domicilios GLT',
            'descripcion': 'Configuración, despacho y seguimiento de entregas a domicilio.',
            'icono': 'bi-truck',
            'orden': 21,
        },
    )


class Migration(migrations.Migration):
    dependencies = [('platform_admin', '0006_modulo_tienda_online')]
    operations = [migrations.RunPython(crear_modulo, migrations.RunPython.noop)]

from django.db import migrations


def registrar_modulo(apps, schema_editor):
    Modulo = apps.get_model('platform_admin', 'Modulo')
    Modulo.objects.using(schema_editor.connection.alias).get_or_create(
        codigo='gastronomia',
        defaults={'nombre': 'Restaurantes y Gastronomía', 'icono': 'bi-cup-hot', 'orden': 17,
                  'descripcion': 'Requiere Inventario, Ventas y Caja activos en la misma sucursal.'},
    )


class Migration(migrations.Migration):
    dependencies = [('platform_admin', '0008_modulo_nomina')]
    operations = [migrations.RunPython(registrar_modulo, migrations.RunPython.noop)]

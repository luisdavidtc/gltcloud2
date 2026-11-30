from django.db import migrations


def preparar_catalogo(apps, schema_editor):
    db = schema_editor.connection.alias
    Plan = apps.get_model('tenants', 'Plan')
    Modulo = apps.get_model('platform_admin', 'Modulo')

    Plan.objects.using(db).update_or_create(
        codigo='prueba',
        defaults={'duracion_prueba_dias': 30},
        create_defaults={'duracion_prueba_dias': 30, 'nombre_comercial': 'Prueba gratuita'},
    )
    for codigo, nombre, icono in (
        ('ventas', 'Ventas', 'bi-cart-check'),
        ('reparaciones', 'Reparaciones', 'bi-tools'),
        ('contabilidad', 'Contabilidad', 'bi-calculator'),
        ('inventario', 'Inventario', 'bi-box-seam'),
        ('clientes', 'Clientes', 'bi-people'),
        ('caja', 'Caja', 'bi-cash-coin'),
    ):
        Modulo.objects.using(db).get_or_create(
            codigo=codigo, defaults={'nombre': nombre, 'icono': icono},
        )


class Migration(migrations.Migration):
    dependencies = [
        ('tenants', '0007_registro_empresa'),
        ('platform_admin', '0008_modulo_nomina'),
    ]

    # El catálogo puede estar en uso tras revertir las tablas del registro.
    operations = [migrations.RunPython(preparar_catalogo, migrations.RunPython.noop)]

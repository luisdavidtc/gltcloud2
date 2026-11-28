"""
Migración de DATOS: agrega "Tienda Online" al catálogo de módulos para que el
Superadministrador pueda activarlo/desactivarlo por empresa desde
`/superadmin/empresas/<id>/modulos/` (pantalla ya existente).

A diferencia de 0003/0004, NO activa el módulo para ninguna empresa: la
Tienda Online expone datos de negocio al público y debe encenderla
explícitamente el Superadministrador.
"""

from django.db import migrations


def crear_modulo(apps, schema_editor):
    Modulo = apps.get_model('platform_admin', 'Modulo')
    Modulo.objects.get_or_create(
        codigo='tienda_online',
        defaults={
            'nombre': 'Tienda Online',
            'descripcion': 'Catálogo público y pedidos en línea sincronizados con el inventario.',
            'icono': 'bi-shop-window',
            'orden': 19,
        },
    )


def revertir(apps, schema_editor):
    # Conservador, como el resto de backfills: no se borra el módulo (podría
    # tener EmpresaModulo asociados, con on_delete=PROTECT).
    pass


class Migration(migrations.Migration):

    dependencies = [
        ('platform_admin', '0005_mensajes'),
    ]

    operations = [
        migrations.RunPython(crear_modulo, revertir),
    ]

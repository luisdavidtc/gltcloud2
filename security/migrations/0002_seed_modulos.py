"""
Siembra el catálogo inicial de `ModuloProtegido` pedido en el
requerimiento: todos los módulos actuales del sidebar en "No requiere
token", salvo Contabilidad.

Es una migración de datos (no de esquema): `RunPython` con su
`reverse_code` correspondiente, mismo patrón que las migraciones de
siembra ya existentes en el proyecto (ver `dashboard`/`platform_admin`
si aplica `seed_modulos`).
"""

from django.db import migrations

MODULOS_INICIALES = [
    # (codigo, nombre, icono, requiere_token)
    ('dashboard', 'Dashboard', 'bi-speedometer2', False),
    ('ventas', 'Ventas', 'bi-receipt', False),
    ('inventario', 'Inventario', 'bi-box-seam', False),
    ('clientes', 'Clientes', 'bi-people', False),
    ('compras', 'Compras', 'bi-cart-plus', False),
    ('servicio_tecnico', 'Servicio Técnico', 'bi-tools', False),
    ('caja', 'Caja', 'bi-cash-coin', False),
    ('contabilidad', 'Contabilidad', 'bi-calculator', True),
]


def sembrar_modulos(apps, schema_editor):
    ModuloProtegido = apps.get_model('security', 'ModuloProtegido')
    for codigo, nombre, icono, requiere_token in MODULOS_INICIALES:
        ModuloProtegido.objects.get_or_create(
            codigo=codigo,
            defaults={'nombre': nombre, 'icono': icono, 'requiere_token': requiere_token},
        )


def eliminar_modulos(apps, schema_editor):
    ModuloProtegido = apps.get_model('security', 'ModuloProtegido')
    codigos = [codigo for codigo, *_ in MODULOS_INICIALES]
    ModuloProtegido.objects.filter(codigo__in=codigos).delete()


class Migration(migrations.Migration):

    dependencies = [
        ('security', '0001_initial'),
    ]

    operations = [
        migrations.RunPython(sembrar_modulos, eliminar_modulos),
    ]

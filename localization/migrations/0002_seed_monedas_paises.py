"""
Migración de datos de la Fase 1 del multipaís: crea el catálogo inicial
de `Moneda` y `Pais` — Colombia y Venezuela, tal como pide el alcance
de esta entrega, con la arquitectura ya lista para agregar más países
después (punto 18 del pedido) sin otra migración de esquema, solo
filas nuevas.

No toca ninguna tabla existente del proyecto ni ninguna `Empresa` —
esa parte es la siguiente migración (`0003_backfill_empresapais_colombia.py`).

Reversible: el `reverse_code` borra únicamente las filas que esta
migración creó (por código, no por rango de ID) — comprobado en las
pruebas: revertir y volver a migrar deja el catálogo idéntico al
original.
"""

from django.db import migrations


MONEDAS = [
    # código, nombre, símbolo
    ('COP', 'Peso colombiano', '$'),
    ('VES', 'Bolívar', 'Bs.'),
    ('USD', 'Dólar estadounidense', '$'),
]

PAISES = [
    # código, nombre, bandera, moneda_predeterminada, identificador_fiscal, orden
    ('CO', 'Colombia', '🇨🇴', 'COP', 'NIT', 1),
    ('VE', 'Venezuela', '🇻🇪', 'VES', 'RIF', 2),
]


def crear_catalogo(apps, schema_editor):
    Moneda = apps.get_model('localization', 'Moneda')
    Pais = apps.get_model('localization', 'Pais')

    monedas_por_codigo = {}
    for codigo, nombre, simbolo in MONEDAS:
        moneda, _creada = Moneda.objects.get_or_create(
            codigo=codigo, defaults={'nombre': nombre, 'simbolo': simbolo, 'activa': True},
        )
        monedas_por_codigo[codigo] = moneda

    for codigo, nombre, bandera, moneda_default, identificador, orden in PAISES:
        Pais.objects.get_or_create(
            codigo=codigo,
            defaults={
                'nombre': nombre,
                'bandera_emoji': bandera,
                'moneda_predeterminada': monedas_por_codigo[moneda_default],
                'identificador_fiscal_nombre': identificador,
                'activo': True,
                'orden': orden,
            },
        )


def eliminar_catalogo(apps, schema_editor):
    Pais = apps.get_model('localization', 'Pais')
    Moneda = apps.get_model('localization', 'Moneda')
    Pais.objects.filter(codigo__in=[c for c, *_ in PAISES]).delete()
    Moneda.objects.filter(codigo__in=[c for c, *_ in MONEDAS]).delete()


class Migration(migrations.Migration):

    dependencies = [
        ('localization', '0001_initial'),
    ]

    operations = [
        migrations.RunPython(crear_catalogo, eliminar_catalogo),
    ]

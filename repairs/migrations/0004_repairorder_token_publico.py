"""
Agrega el campo token_publico (UUID) a RepairOrder, usado para construir
la URL pública de consulta de estado (QR).

Se hace en 3 pasos, siguiendo la guía oficial de Django para agregar
campos únicos a tablas con datos existentes
(https://docs.djangoproject.com/en/5.1/howto/writing-migrations/#migrations-that-add-unique-fields):

1. Se agrega el campo como nullable, sin restricción unique todavía.
2. Se rellena cada fila existente con un UUID distinto (RunPython).
3. Se aplica la restricción unique + not null.

Este enfoque evita que, en PostgreSQL, todas las filas existentes reciban
el mismo valor por defecto al agregar la columna (lo que rompería la
restricción unique si hay más de una orden ya creada).
"""

import uuid

from django.db import migrations, models


def poblar_tokens_unicos(apps, schema_editor):
    RepairOrder = apps.get_model('repairs', 'RepairOrder')
    for orden in RepairOrder.objects.all():
        orden.token_publico = uuid.uuid4()
        orden.save(update_fields=['token_publico'])


def revertir_poblado(apps, schema_editor):
    # No es necesario hacer nada: al revertir se elimina la columna completa.
    pass


class Migration(migrations.Migration):

    dependencies = [
        ('repairs', '0003_repairorder_concepto_servicio'),
    ]

    operations = [
        migrations.AddField(
            model_name='repairorder',
            name='token_publico',
            field=models.UUIDField(
                null=True,
                editable=False,
                verbose_name='Token de consulta pública',
                help_text=(
                    'Identificador no secuencial usado en la URL pública de '
                    'consulta (QR). Evita que el cliente pueda adivinar/enumerar '
                    'otras órdenes cambiando el número consecutivo en la URL.'
                ),
            ),
        ),
        migrations.RunPython(poblar_tokens_unicos, revertir_poblado),
        migrations.AlterField(
            model_name='repairorder',
            name='token_publico',
            field=models.UUIDField(
                default=uuid.uuid4,
                editable=False,
                unique=True,
                verbose_name='Token de consulta pública',
                help_text=(
                    'Identificador no secuencial usado en la URL pública de '
                    'consulta (QR). Evita que el cliente pueda adivinar/enumerar '
                    'otras órdenes cambiando el número consecutivo en la URL.'
                ),
            ),
        ),
    ]

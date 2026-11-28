import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    """Paso 1 de 3 (seguro y reversible): agrega `empresa` como FK opcional
    a Proveedor **y** a HistoricalProveedor (la tabla de auditoría de
    django-simple-history, que espeja todos los campos del modelo real).
    Si no se actualiza también la tabla histórica, `simple_history` deja
    de poder registrar cambios sobre Proveedor apenas se agregue el campo
    al modelo real (el esquema de la tabla de auditoría quedaría
    desincronizado del modelo) — por eso ambas se tocan en el mismo paso.
    No modifica ninguna fila existente."""

    dependencies = [
        ('providers', '0001_initial'),
        ('tenants', '0001_initial'),
    ]

    operations = [
        migrations.AddField(
            model_name='proveedor',
            name='empresa',
            field=models.ForeignKey(
                null=True, blank=True,
                on_delete=django.db.models.deletion.CASCADE,
                related_name='proveedores', to='tenants.empresa', verbose_name='Empresa',
            ),
        ),
        migrations.AddField(
            model_name='historicalproveedor',
            name='empresa',
            field=models.ForeignKey(
                null=True, blank=True,
                db_constraint=False, on_delete=django.db.models.deletion.DO_NOTHING,
                related_name='+', to='tenants.empresa', verbose_name='Empresa',
            ),
        ),
    ]

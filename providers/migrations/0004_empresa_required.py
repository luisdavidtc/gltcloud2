import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    """Paso 3 de 3 (seguro porque corre después del backfill del paso 2,
    que garantizó que ninguna fila -ni de Proveedor ni de
    HistoricalProveedor- quedó con empresa=NULL): hace `empresa`
    obligatorio en ambas tablas y mueve la unicidad de `nit` de global a
    "única por empresa" en Proveedor (HistoricalProveedor nunca tuvo esa
    unicidad, así que no requiere cambio ahí)."""

    dependencies = [
        ('providers', '0003_backfill_empresa'),
    ]

    operations = [
        migrations.AlterField(
            model_name='proveedor',
            name='empresa',
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.CASCADE,
                related_name='proveedores', to='tenants.empresa', verbose_name='Empresa',
            ),
        ),
        migrations.AlterField(
            model_name='proveedor',
            name='nit',
            field=models.CharField(
                max_length=30, verbose_name='NIT / RUT',
                help_text='Identificación tributaria del proveedor. No se permiten duplicados dentro de la misma empresa.',
            ),
        ),
        migrations.AlterUniqueTogether(
            name='proveedor',
            unique_together={('empresa', 'nit')},
        ),
        migrations.AlterField(
            model_name='historicalproveedor',
            name='empresa',
            field=models.ForeignKey(
                db_constraint=False, on_delete=django.db.models.deletion.DO_NOTHING,
                related_name='+', to='tenants.empresa', verbose_name='Empresa',
            ),
        ),
    ]

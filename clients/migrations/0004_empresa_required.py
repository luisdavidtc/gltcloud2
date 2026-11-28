import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    """Paso 3 de 3 (seguro porque corre después del backfill del paso 2):
    hace `empresa` obligatorio y mueve la unicidad de `documento` de
    global a "única por empresa"."""

    dependencies = [
        ('clients', '0003_backfill_empresa'),
    ]

    operations = [
        migrations.AlterField(
            model_name='client',
            name='empresa',
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.CASCADE,
                related_name='clientes', to='tenants.empresa', verbose_name='Empresa',
            ),
        ),
        migrations.AlterField(
            model_name='client',
            name='documento',
            field=models.CharField(max_length=30, verbose_name='Documento (cédula)'),
        ),
        migrations.AlterUniqueTogether(
            name='client',
            unique_together={('empresa', 'documento')},
        ),
    ]

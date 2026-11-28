import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    """Paso 3 de 3: hace `empresa` obligatorio. `numero_orden` y
    `token_publico` siguen únicos de forma global (ver docstring del
    modelo)."""

    dependencies = [
        ('repairs', '0007_backfill_empresa'),
    ]

    operations = [
        migrations.AlterField(
            model_name='repairorder',
            name='empresa',
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.CASCADE,
                related_name='ordenes_servicio', to='tenants.empresa', verbose_name='Empresa',
            ),
        ),
    ]

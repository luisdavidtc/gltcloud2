import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    """Paso 1 de 3 (Auditoría Fase 1 - Reparaciones): agrega `empresa`
    como FK opcional a RepairOrder. No modifica ninguna fila existente."""

    dependencies = [
        ('repairs', '0005_repairevidence'),
        ('tenants', '0001_initial'),
    ]

    operations = [
        migrations.AddField(
            model_name='repairorder',
            name='empresa',
            field=models.ForeignKey(
                null=True, blank=True,
                on_delete=django.db.models.deletion.CASCADE,
                related_name='ordenes_servicio', to='tenants.empresa', verbose_name='Empresa',
            ),
        ),
    ]

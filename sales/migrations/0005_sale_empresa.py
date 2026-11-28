import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    """Paso 1 de 3 (Auditoría Fase 1 - Ventas): agrega `empresa` como FK
    opcional a Sale. No modifica ninguna fila existente."""

    dependencies = [
        ('sales', '0004_alter_sale_metodo_pago'),
        ('tenants', '0001_initial'),
    ]

    operations = [
        migrations.AddField(
            model_name='sale',
            name='empresa',
            field=models.ForeignKey(
                null=True, blank=True,
                on_delete=django.db.models.deletion.CASCADE,
                related_name='ventas', to='tenants.empresa', verbose_name='Empresa',
            ),
        ),
    ]

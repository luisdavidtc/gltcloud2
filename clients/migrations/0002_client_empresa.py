import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    """Paso 1 de 3 (seguro y reversible): agrega `empresa` como FK opcional
    a Client. No modifica ninguna fila existente."""

    dependencies = [
        ('clients', '0001_initial'),
        ('tenants', '0001_initial'),
    ]

    operations = [
        migrations.AddField(
            model_name='client',
            name='empresa',
            field=models.ForeignKey(
                null=True, blank=True,
                on_delete=django.db.models.deletion.CASCADE,
                related_name='clientes', to='tenants.empresa', verbose_name='Empresa',
            ),
        ),
    ]

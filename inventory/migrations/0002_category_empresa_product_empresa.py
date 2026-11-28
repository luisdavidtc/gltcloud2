import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    """Paso 1 de 3 (seguro y reversible): agrega `empresa` como FK opcional
    a Category y Product. Al ser `null=True`, esta migración no falla ni
    modifica ninguna fila existente; sirve para que la migración de datos
    del siguiente paso pueda ir asignando la empresa fila por fila."""

    dependencies = [
        ('inventory', '0001_initial'),
        ('tenants', '0001_initial'),
    ]

    operations = [
        migrations.AddField(
            model_name='category',
            name='empresa',
            field=models.ForeignKey(
                null=True, blank=True,
                on_delete=django.db.models.deletion.CASCADE,
                related_name='categorias', to='tenants.empresa', verbose_name='Empresa',
            ),
        ),
        migrations.AddField(
            model_name='product',
            name='empresa',
            field=models.ForeignKey(
                null=True, blank=True,
                on_delete=django.db.models.deletion.CASCADE,
                related_name='productos', to='tenants.empresa', verbose_name='Empresa',
            ),
        ),
    ]

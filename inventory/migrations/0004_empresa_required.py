import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    """Paso 3 de 3 (seguro porque corre después del backfill del paso 2,
    cuando ya no queda ninguna fila con empresa=NULL): hace `empresa`
    obligatorio y mueve la unicidad de `nombre`/`codigo` de global a
    "única por empresa" (dos empresas distintas ya pueden tener una
    categoría con el mismo nombre o un producto con el mismo código)."""

    dependencies = [
        ('inventory', '0003_backfill_empresa'),
    ]

    operations = [
        migrations.AlterField(
            model_name='category',
            name='empresa',
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.CASCADE,
                related_name='categorias', to='tenants.empresa', verbose_name='Empresa',
            ),
        ),
        migrations.AlterField(
            model_name='category',
            name='nombre',
            field=models.CharField(max_length=100, verbose_name='Nombre'),
        ),
        migrations.AlterUniqueTogether(
            name='category',
            unique_together={('empresa', 'nombre')},
        ),
        migrations.AlterField(
            model_name='product',
            name='empresa',
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.CASCADE,
                related_name='productos', to='tenants.empresa', verbose_name='Empresa',
            ),
        ),
        migrations.AlterField(
            model_name='product',
            name='codigo',
            field=models.CharField(max_length=50, verbose_name='Código'),
        ),
        migrations.AlterUniqueTogether(
            name='product',
            unique_together={('empresa', 'codigo')},
        ),
    ]

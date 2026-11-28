import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    """Paso 3 de 3: hace `empresa` obligatorio en CashSession y en
    HistoricalCashSession. No se toca la unicidad de `numero` (sigue
    única de forma global) — mismo criterio documentado para
    `Sale.invoice_number` en sales/migrations/0007."""

    dependencies = [
        ('cashregister', '0005_backfill_empresa'),
    ]

    operations = [
        migrations.AlterField(
            model_name='cashsession',
            name='empresa',
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.CASCADE,
                related_name='sesiones_caja', to='tenants.empresa', verbose_name='Empresa',
            ),
        ),
        migrations.AlterField(
            model_name='historicalcashsession',
            name='empresa',
            field=models.ForeignKey(
                db_constraint=False, on_delete=django.db.models.deletion.DO_NOTHING,
                related_name='+', to='tenants.empresa', verbose_name='Empresa',
            ),
        ),
    ]

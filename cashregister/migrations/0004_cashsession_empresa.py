import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    """Paso 1 de 3 (Auditoría Fase 1 - Caja): agrega `empresa` como FK
    opcional a CashSession y a HistoricalCashSession (su tabla de
    auditoría de django-simple-history — mismo criterio que
    providers/migrations/0002 para Proveedor/HistoricalProveedor)."""

    dependencies = [
        ('cashregister', '0003_cashsession_fecha_cierre_cashsession_saldo_final_and_more'),
        ('tenants', '0001_initial'),
    ]

    operations = [
        migrations.AddField(
            model_name='cashsession',
            name='empresa',
            field=models.ForeignKey(
                null=True, blank=True,
                on_delete=django.db.models.deletion.CASCADE,
                related_name='sesiones_caja', to='tenants.empresa', verbose_name='Empresa',
            ),
        ),
        migrations.AddField(
            model_name='historicalcashsession',
            name='empresa',
            field=models.ForeignKey(
                null=True, blank=True,
                db_constraint=False, on_delete=django.db.models.deletion.DO_NOTHING,
                related_name='+', to='tenants.empresa', verbose_name='Empresa',
            ),
        ),
    ]

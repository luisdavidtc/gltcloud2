import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    """Paso 3 de 3: hace `empresa` obligatorio. No se toca la unicidad de
    `invoice_number` (sigue única de forma global) — ver la nota en
    tenants/ENTREGA_AUDITORIA_FASE1.md sobre por qué se dejó así a
    propósito por ahora (no es un problema de aislamiento entre
    empresas, solo hace que el consecutivo de factura se comparta como
    una única secuencia global en vez de reiniciar por empresa)."""

    dependencies = [
        ('sales', '0006_backfill_empresa'),
    ]

    operations = [
        migrations.AlterField(
            model_name='sale',
            name='empresa',
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.CASCADE,
                related_name='ventas', to='tenants.empresa', verbose_name='Empresa',
            ),
        ),
    ]

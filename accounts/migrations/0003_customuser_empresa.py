import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    """Paso 1 de 2 (seguro y reversible): agrega `empresa` como FK opcional
    a CustomUser. No modifica ningún usuario existente — todos quedan con
    `empresa=NULL` hasta el paso 2 (backfill).

    A diferencia de los `empresa` agregados en `clients`/`providers`/etc.
    (que en su paso 3 pasan a ser obligatorios), este campo se queda
    nullable para siempre: el Superadministrador de la plataforma
    (`is_superuser=True`) debe tener `empresa=None` a propósito (ver
    `accounts/models.py` y `tenants/PLAN_GLT_ERP_CLOUD.md` sección 1.1).
    """

    dependencies = [
        ('accounts', '0002_alter_customuser_role'),
        ('tenants', '0001_initial'),
    ]

    operations = [
        migrations.AddField(
            model_name='customuser',
            name='empresa',
            field=models.ForeignKey(
                null=True, blank=True,
                on_delete=django.db.models.deletion.CASCADE,
                related_name='usuarios', to='tenants.empresa', verbose_name='Empresa',
                help_text=(
                    'Empresa (tenant) a la que pertenece este usuario. Vacío '
                    'únicamente para el Superadministrador de la plataforma '
                    '(is_superuser=True); todo usuario de una empresa debe '
                    'tener este campo asignado.'
                ),
            ),
        ),
    ]

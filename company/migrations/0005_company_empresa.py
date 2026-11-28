import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    """Paso 1 de 2 (seguro y reversible) de la corrección del aislamiento
    multiempresa en `company`: agrega `empresa` como OneToOne opcional a
    `Company`. No modifica ninguna fila existente — `Company` (hoy, a lo
    sumo, la única fila pk=1 del antiguo patrón singleton) queda con
    `empresa=NULL` hasta el paso 2 (backfill).

    Se queda nullable para siempre (igual que `CustomUser.empresa`, ver
    `accounts/migrations/0003_customuser_empresa.py`): así una `Company`
    huérfana (si alguna vez existiera, por ejemplo en un entorno de
    pruebas) no bloquea el `migrate`, en vez de forzar un valor por
    defecto arbitrario.
    """

    dependencies = [
        ('company', '0004_alter_printsettings_mostrar_qr'),
        ('tenants', '0001_initial'),
    ]

    operations = [
        migrations.AddField(
            model_name='company',
            name='empresa',
            field=models.OneToOneField(
                null=True, blank=True,
                on_delete=django.db.models.deletion.CASCADE,
                related_name='configuracion', to='tenants.empresa', verbose_name='Empresa',
                help_text='Empresa (tenant) a la que pertenece esta configuración.',
            ),
        ),
    ]

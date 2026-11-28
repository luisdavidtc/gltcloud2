from django.db import migrations, models


class Migration(migrations.Migration):
    """Agrega `Plan.modulos` (M2M hacia `platform_admin.Modulo`). No
    requiere backfill: un ManyToManyField nuevo empieza vacío para todos
    los planes existentes (ningún módulo queda "roto" o mal asignado; el
    Superadministrador los asigna desde la Fase C)."""

    dependencies = [
        ('tenants', '0001_initial'),
        ('platform_admin', '0001_initial'),
    ]

    operations = [
        migrations.AddField(
            model_name='plan',
            name='modulos',
            field=models.ManyToManyField(
                blank=True, related_name='planes', to='platform_admin.modulo',
                verbose_name='Módulos incluidos',
                help_text=(
                    'Módulos que trae este plan por defecto al asignarlo a una empresa. '
                    'El Superadministrador puede activar/desactivar módulos puntuales por '
                    'empresa después, sin depender de esto (ver platform_admin.EmpresaModulo).'
                ),
            ),
        ),
    ]

"""Paso 2 de 2 (seguro y reversible): migración de DATOS, no de esquema.

Asigna la única `Empresa` existente (la misma que ya usan
`inventory`/`clients`/`providers`/etc. vía sus `tenant_utils.py`
temporales) a todos los usuarios que hoy tienen `empresa=NULL` **y no
son superusuarios**. Los superusuarios (`is_superuser=True`) se dejan
intencionalmente con `empresa=NULL`: son quienes cumplen la regla de
seguridad del panel `/superadmin/` (Fase C). Si no existiera ninguna
Empresa todavía (instalación nueva sin datos), no crea ninguna — a
diferencia de los backfills de `clients`/`providers` (que sí crean una
Empresa desde `company.Company` si hace falta), aquí no hace falta:
para cuando este backfill corre, `tenants`, `inventory`, `clients` y
`providers` ya tuvieron oportunidad de crear esa fila si hacía falta, y
si de verdad no hay ninguna Empresa es porque tampoco hay usuarios
antiguos que backfillear (instalación limpia).
"""

from django.db import migrations


def asignar_empresa_a_usuarios_existentes(apps, schema_editor):
    CustomUser = apps.get_model('accounts', 'CustomUser')
    Empresa = apps.get_model('tenants', 'Empresa')

    pendientes = CustomUser.objects.filter(empresa__isnull=True, is_superuser=False)
    if not pendientes.exists():
        return  # nada que hacer (instalación nueva, o ya migrado)

    empresa = Empresa.objects.order_by('id').first()
    if not empresa:
        return  # instalación nueva sin ninguna Empresa todavía: nada que asignar

    pendientes.update(empresa=empresa)


def revertir(apps, schema_editor):
    # Conservador a propósito, igual que el resto de backfills del
    # proyecto (ver clients/migrations/0003_backfill_empresa.py): no
    # deshace la asignación, solo permite que `migrate` retroceda sin error.
    pass


class Migration(migrations.Migration):

    dependencies = [
        ('accounts', '0003_customuser_empresa'),
        ('tenants', '0001_initial'),
    ]

    operations = [
        migrations.RunPython(asignar_empresa_a_usuarios_existentes, revertir),
    ]

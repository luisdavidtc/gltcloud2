"""
Fase L, paso 2 de 2 (ver tenants/PLAN_CATALOGO_MAESTRO_MULTIEMPRESA.md,
sección 8, Fase L): si en el momento de correr esta migración existe
**exactamente una** Empresa en el sistema, se marca automáticamente
como principal — así lo pide el punto 10 del pedido original
("si actualmente existe una única empresa, establecerla como Empresa
Principal"). Si ya existen varias, no se elige por nadie: quedan todas
en `es_principal=False` hasta que el Superadministrador marque una a
mano desde /superadmin/.

100% aditivo, no borra ni modifica ningún otro dato.
"""

from django.db import migrations


def marcar_principal_si_hay_una_sola(apps, schema_editor):
    Empresa = apps.get_model('tenants', 'Empresa')
    total = Empresa.objects.count()
    if total == 1:
        Empresa.objects.update(es_principal=True)


def revertir(apps, schema_editor):
    # No reversible con exactitud (no hay forma de saber si estaba
    # marcada antes de esta migración por otra razón) — no-op
    # documentado, igual que 0003_sync_empresa_estado_con_suscripcion.
    pass


class Migration(migrations.Migration):

    dependencies = [
        ('tenants', '0004_es_principal_y_empresaacceso'),
    ]

    operations = [
        migrations.RunPython(marcar_principal_si_hay_una_sola, revertir),
    ]

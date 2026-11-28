"""
Migración de DATOS (no de esquema).

A diferencia de `0002_backfill_modulos_empresas_existentes` (que solo
toca empresas que el Superadministrador *nunca* ha configurado, para
respetar cualquier decisión explícita que ya haya tomado), esta
migración activa el módulo `compras` para **todas** las empresas,
incluidas las que ya tienen `EmpresaModulo` configurado.

Es seguro hacerlo así de manera forzada porque, a esta fecha, `compras`
no tiene ninguna lógica de negocio ni modelos propios todavía (ver
`core/views.py::CATALOGO_PROXIMAMENTE`) — activarlo solo hace que el
submenú "Compras" del sidebar aparezca con sus 4 ítems marcados
"Próximamente". No expone datos ni funcionalidad real de ninguna
empresa. Cuando Compras tenga lógica de negocio real, activar/desactivar
el módulo debe volver a ser una decisión explícita del
Superadministrador por empresa, y esta migración no debe usarse como
plantilla para eso.
"""

from django.db import migrations


def activar_compras_en_todas_las_empresas(apps, schema_editor):
    Empresa = apps.get_model('tenants', 'Empresa')
    Modulo = apps.get_model('platform_admin', 'Modulo')
    EmpresaModulo = apps.get_model('platform_admin', 'EmpresaModulo')

    modulo_compras, _ = Modulo.objects.get_or_create(
        codigo='compras',
        defaults={'nombre': 'Compras', 'icono': 'bi-cart-plus', 'orden': 1},
    )

    for empresa in Empresa.objects.all():
        EmpresaModulo.objects.update_or_create(
            empresa=empresa, modulo=modulo_compras,
            defaults={'activo': True},
        )


def revertir(apps, schema_editor):
    # Conservador a propósito, igual que el resto de backfills del
    # proyecto: no se desactiva nada al revertir la migración.
    pass


class Migration(migrations.Migration):

    dependencies = [
        ('platform_admin', '0002_backfill_modulos_empresas_existentes'),
        ('tenants', '0001_initial'),
    ]

    operations = [
        migrations.RunPython(activar_compras_en_todas_las_empresas, revertir),
    ]

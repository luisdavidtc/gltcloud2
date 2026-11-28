"""
Fase N, paso 2 de 3 (ver tenants/PLAN_CATALOGO_MAESTRO_MULTIEMPRESA.md):
por cada Proveedor existente, crea su fila de disponibilidad para su
propia `empresa`, copiando condición de pago y cupo de crédito.
100% aditivo — no modifica los campos heredados en Proveedor.
"""

from django.db import migrations


def backfill(apps, schema_editor):
    Proveedor = apps.get_model('providers', 'Proveedor')
    ProveedorEmpresa = apps.get_model('providers', 'ProveedorEmpresa')

    for proveedor in Proveedor.objects.all():
        ProveedorEmpresa.objects.get_or_create(
            proveedor=proveedor, empresa=proveedor.empresa,
            defaults={
                'condicion_pago_dias': proveedor.condicion_pago_dias,
                'cupo_credito': proveedor.cupo_credito,
            },
        )

    total_proveedores = Proveedor.objects.count()
    total_disponibilidad = ProveedorEmpresa.objects.count()
    assert total_disponibilidad >= total_proveedores, (
        f'Backfill incompleto de ProveedorEmpresa: {total_disponibilidad} filas '
        f'creadas para {total_proveedores} proveedores existentes.'
    )


def revertir(apps, schema_editor):
    pass


class Migration(migrations.Migration):

    dependencies = [
        ('providers', '0007_historicalproveedor_alcance_proveedor_alcance_and_more'),
    ]

    operations = [
        migrations.RunPython(backfill, revertir),
    ]

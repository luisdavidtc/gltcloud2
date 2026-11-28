"""
Fase N, paso 2 de 3 (ver tenants/PLAN_CATALOGO_MAESTRO_MULTIEMPRESA.md):
por cada Client existente, crea su fila de disponibilidad para su
propia `empresa`, copiando el límite de crédito y saldo utilizado que
ya tenía. 100% aditivo — no modifica los campos heredados en Client.
"""

from django.db import migrations


def backfill(apps, schema_editor):
    Client = apps.get_model('clients', 'Client')
    ClienteEmpresa = apps.get_model('clients', 'ClienteEmpresa')

    for cliente in Client.objects.all():
        ClienteEmpresa.objects.get_or_create(
            cliente=cliente, empresa=cliente.empresa,
            defaults={
                'limite_credito': cliente.limite_credito,
                'saldo_utilizado': cliente.saldo_utilizado,
            },
        )

    total_clientes = Client.objects.count()
    total_disponibilidad = ClienteEmpresa.objects.count()
    assert total_disponibilidad >= total_clientes, (
        f'Backfill incompleto de ClienteEmpresa: {total_disponibilidad} filas '
        f'creadas para {total_clientes} clientes existentes.'
    )


def revertir(apps, schema_editor):
    pass


class Migration(migrations.Migration):

    dependencies = [
        ('clients', '0007_client_alcance_alter_client_empresa_and_more'),
    ]

    operations = [
        migrations.RunPython(backfill, revertir),
    ]

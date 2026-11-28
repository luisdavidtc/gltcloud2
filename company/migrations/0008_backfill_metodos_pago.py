"""Paso 2 de 2 (seguro y reversible): siembra el catálogo inicial de
métodos de pago (los mismos 7 que antes estaban fijos en
`sales.Sale.MetodoPago`: Efectivo, Tarjeta Débito, Tarjeta Crédito,
Transferencia, Nequi, Daviplata y Crédito) para cada `Company` que ya
existía antes de este cambio.

Duplica a propósito la lista de `company.models.PaymentMethod.
crear_predeterminados` (las migraciones de datos usan los modelos
"históricos" de `apps.get_model`, que no traen los métodos ni
classmethods definidos en el archivo actual de models.py, así que no se
puede llamar directamente al método real). Si en el futuro cambia el
catálogo por defecto en el código, esta migración no se actualiza: es
una foto fija de lo que necesitaban las instalaciones existentes en el
momento de introducir este cambio.
"""

from django.db import migrations

PREDETERMINADOS = [
    # (nombre, codigo, icono, afecta_caja)
    ('Efectivo', 'efectivo', '💵', True),
    ('Tarjeta Débito', 'tarjeta_debito', '💳', False),
    ('Tarjeta Crédito', 'tarjeta_credito', '💳', False),
    ('Transferencia', 'transferencia', '🏦', False),
    ('Nequi', 'nequi', '📱', False),
    ('Daviplata', 'daviplata', '📱', False),
    ('Crédito', 'credito', '📦', False),
]


def sembrar_metodos_pago(apps, schema_editor):
    Company = apps.get_model('company', 'Company')
    PaymentMethod = apps.get_model('company', 'PaymentMethod')

    for company in Company.objects.all():
        if PaymentMethod.objects.filter(company=company).exists():
            continue
        for orden, (nombre, codigo, icono, afecta_caja) in enumerate(PREDETERMINADOS):
            PaymentMethod.objects.create(
                company=company, nombre=nombre, codigo=codigo, icono=icono,
                afecta_caja=afecta_caja, orden=orden,
            )


def revertir(apps, schema_editor):
    # Conservador a propósito (mismo criterio que el resto de backfills
    # del proyecto): no borra los métodos ya creados, solo permite que
    # `migrate` retroceda sin error. Si algún método ya se usó en una
    # venta, tampoco se podría borrar sin violar el PROTECT desde
    # SalePayment.
    pass


class Migration(migrations.Migration):

    dependencies = [
        ('company', '0007_paymentmethod'),
    ]

    operations = [
        migrations.RunPython(sembrar_metodos_pago, revertir),
    ]

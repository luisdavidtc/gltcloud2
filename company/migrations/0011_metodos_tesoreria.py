from django.db import migrations

# (nombre, codigo, icono) — mismos valores que company.tesoreria.METODOS_TESORERIA.
# Se repiten aquí a propósito: una migración no debe importar código de la app,
# que puede cambiar después.
METODOS = [
    ('BANCO BANCOLOMBIA', 'banco-bancolombia', '🏦'),
    ('ADDI', 'addi', '🟣'),
    ('BANCO BBVA', 'banco-bbva', '🏦'),
    ('CAJA MAYOR', 'caja-mayor', '💰'),
]


def crear_metodos(apps, schema_editor):
    Company = apps.get_model('company', 'Company')
    PaymentMethod = apps.get_model('company', 'PaymentMethod')
    for company in Company.objects.all():
        existentes = set(PaymentMethod.objects.filter(company=company).values_list('codigo', flat=True))
        siguiente = PaymentMethod.objects.filter(company=company).count()
        for nombre, codigo, icono in METODOS:
            if codigo in existentes:
                continue
            PaymentMethod.objects.create(
                company=company, nombre=nombre, codigo=codigo, icono=icono,
                afecta_caja=False, activo=True, orden=siguiente,
            )
            siguiente += 1


class Migration(migrations.Migration):

    dependencies = [
        ('company', '0010_movimiento_metodo_pago'),
    ]

    operations = [
        # Sin reversa de datos: borrar métodos podría romper ventas ya hechas con ellos.
        migrations.RunPython(crear_metodos, migrations.RunPython.noop),
    ]

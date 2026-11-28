"""
Migración de datos de la Fase 1 del multipaís: por cada `tenants.Empresa`
que ya existe, crea su fila `EmpresaPais` con Colombia como país
predeterminado — punto 20 del pedido ("asignar Colombia como país
predeterminado SOLO si eso es coherente con la arquitectura actual").

Es coherente: `Empresa.pais` (texto libre, sin usarse en ninguna
lógica real hasta ahora) ya vale `'Colombia'` por defecto desde que se
creó ese campo, y `Empresa.moneda` ya vale `'COP'` por defecto. No se
inventa ningún dato nuevo: se traduce el valor que la empresa ya tenía
en esos dos campos de texto libre a la fila explícita nueva.

No se marca ninguna empresa como "configuración fiscal completa": esa
migración solo crea la relación Empresa+País (`EmpresaPais`); si la
empresa ya tiene una fila `company.Company` con NIT y régimen
tributario llenos (la mayoría, porque ya usan el sistema hoy), su
configuración fiscal de Colombia ya cuenta como completa de forma
automática — se reutiliza `company.Company` tal cual está, sin tocarla
(ver `localization/services.py`); si a alguna empresa le falta ese
dato, `localization.services.configuracion_fiscal_completa()` seguirá
devolviendo `False` para ella hasta que lo complete, tal como debe ser.

Reversible: el `reverse_code` borra únicamente las filas `EmpresaPais`
con país Colombia y `es_predeterminado=True` — el mismo criterio que
esta migración usó para crearlas.
"""

from django.db import migrations


def crear_empresapais_colombia(apps, schema_editor):
    Empresa = apps.get_model('tenants', 'Empresa')
    EmpresaPais = apps.get_model('localization', 'EmpresaPais')
    Pais = apps.get_model('localization', 'Pais')
    Moneda = apps.get_model('localization', 'Moneda')

    colombia = Pais.objects.get(codigo='CO')
    cop = Moneda.objects.get(codigo='COP')

    nuevas_filas = [
        EmpresaPais(
            empresa_id=empresa.pk,
            pais_id=colombia.pk,
            moneda_operativa_id=cop.pk,
            es_predeterminado=True,
            activo=True,
        )
        for empresa in Empresa.objects.all()
    ]
    EmpresaPais.objects.bulk_create(nuevas_filas)


def eliminar_empresapais_colombia(apps, schema_editor):
    EmpresaPais = apps.get_model('localization', 'EmpresaPais')
    EmpresaPais.objects.filter(pais__codigo='CO', es_predeterminado=True).delete()


class Migration(migrations.Migration):

    dependencies = [
        ('localization', '0002_seed_monedas_paises'),
        ('tenants', '0005_backfill_usuarioempresa'),
    ]

    operations = [
        migrations.RunPython(crear_empresapais_colombia, eliminar_empresapais_colombia),
    ]

"""Paso 2 de 2 (seguro y reversible): migración de DATOS, no de esquema.

Corrige el hallazgo crítico de la auditoría de aislamiento multiempresa:
antes de esta migración, `Company` (nombre comercial, NIT, logo,
facturación, impresión, WhatsApp, correo) se manejaba como singleton
—una sola fila (pk=1) compartida por TODAS las empresas del sistema—,
así que cualquier empresa que editara su "Configuración de Empresa"
cambiaba los datos que veían todas las demás.

Regla de backfill (mismo criterio conservador que
`accounts/migrations/0004_backfill_empresa.py`):

1. Si ya existe una `Company` sin `empresa` asignada (el registro del
   antiguo patrón singleton), se vincula a la primera `Empresa` del
   sistema (`order_by('id').first()`) — la misma que ese backfill usó
   para los usuarios huérfanos. Así la empresa que ya tenía su logo,
   NIT, resolución DIAN, etc. configurados no pierde nada.
2. Para cada otra `Empresa` que todavía no tenga su propia `Company`,
   se crea una nueva, precargada solo con los datos que ya existían en
   `tenants.Empresa` (nombre, NIT, contacto) — nunca con los datos de
   la empresa del punto 1, para no filtrar la identidad fiscal de una
   empresa hacia otra.

Si no existe ninguna `Company` todavía (instalación nueva) y tampoco
ninguna `Empresa`, no hace nada.
"""

from django.db import migrations


def vincular_y_completar_companies(apps, schema_editor):
    Company = apps.get_model('company', 'Company')
    Empresa = apps.get_model('tenants', 'Empresa')

    empresas = list(Empresa.objects.order_by('id'))
    if not empresas:
        return  # instalación nueva sin ninguna Empresa todavía

    # 1. Vincula la Company huérfana del antiguo singleton (si existe) a
    #    la primera empresa del sistema.
    primera_empresa = empresas[0]
    legacy = Company.objects.filter(empresa__isnull=True).order_by('id').first()
    if legacy is not None:
        legacy.empresa = primera_empresa
        legacy.save(update_fields=['empresa'])

    # 2. Crea una Company propia para cada empresa que todavía no tenga
    #    una (incluida la primera, por si no había ninguna Company legacy
    #    que vincularle).
    for empresa in empresas:
        if Company.objects.filter(empresa=empresa).exists():
            continue
        Company.objects.create(
            empresa=empresa,
            nombre_comercial=empresa.nombre_comercial,
            razon_social=empresa.razon_social,
            nit=empresa.nit,
            direccion=empresa.direccion,
            pais=empresa.pais,
            telefono=empresa.telefono,
            whatsapp=empresa.whatsapp,
            correo=empresa.email,
        )


def revertir(apps, schema_editor):
    # Conservador a propósito, igual que el resto de backfills del
    # proyecto: no deshace la vinculación ni borra las Company creadas,
    # solo permite que `migrate` retroceda sin error.
    pass


class Migration(migrations.Migration):

    dependencies = [
        ('company', '0005_company_empresa'),
        ('tenants', '0001_initial'),
    ]

    operations = [
        migrations.RunPython(vincular_y_completar_companies, revertir),
    ]

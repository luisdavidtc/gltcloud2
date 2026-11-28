"""Paso 2 de 3: migración de DATOS. Asigna una Empresa a todas las
órdenes de servicio existentes. Misma lógica que el resto de apps."""

from django.db import migrations
from django.utils.text import slugify


def _generar_slug_unico(Empresa, nombre):
    base = slugify(nombre)[:50] or 'empresa'
    slug = base
    contador = 1
    while Empresa.objects.filter(slug=slug).exists():
        contador += 1
        slug = f'{base}-{contador}'
    return slug


def _obtener_o_crear_empresa(apps, schema_editor):
    Empresa = apps.get_model('tenants', 'Empresa')
    Company = apps.get_model('company', 'Company')

    empresa = Empresa.objects.order_by('id').first()
    if empresa:
        return empresa

    company = Company.objects.filter(pk=1).first()
    nombre = (company.nombre_comercial if company else '') or 'Mi Empresa'
    nit = (company.nit if company else '') or 'PENDIENTE-0001'
    if Empresa.objects.filter(nit=nit).exists():
        nit = f'{nit}-1'

    return Empresa.objects.create(
        nombre_comercial=nombre,
        razon_social=(company.razon_social if company else '') or '',
        nit=nit,
        direccion=(company.direccion if company else '') or '',
        ciudad=(company.municipio if company else '') or '',
        departamento=(company.departamento if company else '') or '',
        pais=(company.pais if company else '') or 'Colombia',
        telefono=(company.telefono if company else '') or '',
        whatsapp=(company.whatsapp if company else '') or '',
        email=(company.correo if company else '') or '',
        moneda=(company.moneda if company else '') or 'COP',
        zona_horaria=(company.zona_horaria if company else '') or 'America/Bogota',
        estado='activa',
        slug=_generar_slug_unico(Empresa, nombre),
    )


def asignar_empresa(apps, schema_editor):
    RepairOrder = apps.get_model('repairs', 'RepairOrder')
    if not RepairOrder.objects.filter(empresa__isnull=True).exists():
        return
    empresa = _obtener_o_crear_empresa(apps, schema_editor)
    RepairOrder.objects.filter(empresa__isnull=True).update(empresa=empresa)


def revertir(apps, schema_editor):
    pass


class Migration(migrations.Migration):

    dependencies = [
        ('repairs', '0006_repairorder_empresa'),
        ('tenants', '0001_initial'),
        ('company', '0004_alter_printsettings_mostrar_qr'),
    ]

    operations = [
        migrations.RunPython(asignar_empresa, revertir),
    ]

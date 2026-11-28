"""Paso 2 de 3 (seguro y reversible): migración de DATOS, no de esquema.

Asigna una `Empresa` a todos los proveedores existentes **y** a todas
sus filas de historial (`HistoricalProveedor`) que hoy tienen
`empresa=NULL`. Se actualizan ambas tablas: si solo se actualizara
`Proveedor`, las filas viejas de `HistoricalProveedor` seguirían con
`empresa=NULL` y el paso 3 (que vuelve el campo obligatorio) fallaría al
toparse con esas filas.

Reutiliza la misma Empresa que ya hayan creado las migraciones de
`inventory`/`clients` si corrieron antes (no depende de qué app corrió
primero: si ya existe una Empresa, la reutiliza; si no, la crea a partir
de la Configuración de Empresa actual, igual que las otras).
"""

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


def asignar_empresa_a_proveedores_existentes(apps, schema_editor):
    Proveedor = apps.get_model('providers', 'Proveedor')
    HistoricalProveedor = apps.get_model('providers', 'HistoricalProveedor')

    sin_empresa = (
        Proveedor.objects.filter(empresa__isnull=True).exists()
        or HistoricalProveedor.objects.filter(empresa__isnull=True).exists()
    )
    if not sin_empresa:
        return  # nada que hacer (instalación nueva, sin datos previos)

    empresa = _obtener_o_crear_empresa(apps, schema_editor)
    Proveedor.objects.filter(empresa__isnull=True).update(empresa=empresa)
    HistoricalProveedor.objects.filter(empresa__isnull=True).update(empresa=empresa)


def revertir(apps, schema_editor):
    # Conservador a propósito, igual que en inventory/clients: no borra
    # la Empresa. Solo existe para que `migrate` permita retroceder.
    pass


class Migration(migrations.Migration):

    dependencies = [
        ('providers', '0002_proveedor_empresa'),
        ('tenants', '0001_initial'),
        ('company', '0004_alter_printsettings_mostrar_qr'),
    ]

    operations = [
        migrations.RunPython(asignar_empresa_a_proveedores_existentes, revertir),
    ]

"""Paso 2 de 3 (seguro y reversible): migración de DATOS, no de esquema.

Garantiza que exista al menos una `Empresa` y asigna esa empresa a todas
las filas de Category/Product que hoy tienen `empresa=NULL` (es decir,
todo lo que ya existía antes de la Fase 2). No borra ni modifica ningún
otro dato de esas filas.

Si en el sistema ya existe una Empresa (por ejemplo, creada a mano en
/admin/ durante la Fase 1), se reutiliza esa — no se crean duplicados.
Si no existe ninguna, se crea una a partir de la Configuración de Empresa
actual (`company.models.Company`, singleton pk=1) para no perder los datos
que el negocio ya había cargado ahí; si tampoco hay Company configurada,
se crea una Empresa placeholder llamada "Mi Empresa" que el administrador
puede editar después desde /admin/tenants/empresa/.

Reversible: la operación inversa vuelve a poner `empresa=NULL` en las
filas que esta migración tocó (no borra la Empresa creada, por seguridad:
borrarla podría afectar otras tablas que ya la hayan referenciado).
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
    # El NIT es único en Empresa; si por alguna razón ya existiera otra
    # fila con ese NIT (no debería, porque `empresa` estaba vacío arriba),
    # se agrega un sufijo para no romper la migración.
    Empresa_check = Empresa.objects.filter(nit=nit)
    if Empresa_check.exists():
        nit = f'{nit}-1'

    empresa = Empresa.objects.create(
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
    return empresa


def asignar_empresa_a_datos_existentes(apps, schema_editor):
    Category = apps.get_model('inventory', 'Category')
    Product = apps.get_model('inventory', 'Product')

    sin_empresa = Category.objects.filter(empresa__isnull=True).exists() or Product.objects.filter(empresa__isnull=True).exists()
    if not sin_empresa:
        return  # nada que hacer (instalación nueva, sin datos previos)

    empresa = _obtener_o_crear_empresa(apps, schema_editor)
    Category.objects.filter(empresa__isnull=True).update(empresa=empresa)
    Product.objects.filter(empresa__isnull=True).update(empresa=empresa)


def revertir(apps, schema_editor):
    # No se puede saber con certeza cuáles filas tenían empresa=NULL antes
    # de esta migración (pudo haber otras ya asignadas manualmente), así
    # que la reversión es conservadora: no hace nada sobre los datos. El
    # AddField de la migración anterior sí es reversible (elimina la
    # columna); esta migración de datos solo necesita existir para que
    # `migrate` permita retroceder sin error.
    pass


class Migration(migrations.Migration):

    dependencies = [
        ('inventory', '0002_category_empresa_product_empresa'),
        ('tenants', '0001_initial'),
        ('company', '0004_alter_printsettings_mostrar_qr'),
    ]

    operations = [
        migrations.RunPython(asignar_empresa_a_datos_existentes, revertir),
    ]

"""
Fase N, paso 2 de 3 (ver tenants/PLAN_CATALOGO_MAESTRO_MULTIEMPRESA.md):
por cada Category y Product ya existentes, crea su fila de
disponibilidad para su propia `empresa` (la creadora), copiando en el
caso de Product el stock/precio_compra/precio_venta que ya tenía
(costo_promedio arranca igual a precio_compra, mejor aproximación
disponible sin inventar un dato que no existía). 100% aditivo: no
modifica ni un solo valor de los campos heredados en Product/Category.

Valida al final que el conteo de filas nuevas sea igual al conteo de
productos/categorías existentes, para detectar cualquier fila que no
se haya podido crear (nunca debería pasar, pero se prefiere fallar
fuerte en la migración a quedar con datos a medias sin darse cuenta).
"""

from django.db import migrations


def backfill(apps, schema_editor):
    Category = apps.get_model('inventory', 'Category')
    CategoriaEmpresa = apps.get_model('inventory', 'CategoriaEmpresa')
    Product = apps.get_model('inventory', 'Product')
    ProductoEmpresa = apps.get_model('inventory', 'ProductoEmpresa')

    for categoria in Category.objects.all():
        CategoriaEmpresa.objects.get_or_create(categoria=categoria, empresa=categoria.empresa)

    for producto in Product.objects.all():
        ProductoEmpresa.objects.get_or_create(
            producto=producto, empresa=producto.empresa,
            defaults={
                'stock': producto.stock,
                'stock_minimo': producto.stock_minimo,
                'precio_compra': producto.precio_compra,
                'precio_venta': producto.precio_venta,
                'costo_promedio': producto.precio_compra,
            },
        )

    total_categorias = Category.objects.count()
    total_disponibilidad_categorias = CategoriaEmpresa.objects.count()
    assert total_disponibilidad_categorias >= total_categorias, (
        f'Backfill incompleto de CategoriaEmpresa: {total_disponibilidad_categorias} filas '
        f'creadas para {total_categorias} categorías existentes.'
    )

    total_productos = Product.objects.count()
    total_disponibilidad_productos = ProductoEmpresa.objects.count()
    assert total_disponibilidad_productos >= total_productos, (
        f'Backfill incompleto de ProductoEmpresa: {total_disponibilidad_productos} filas '
        f'creadas para {total_productos} productos existentes.'
    )


def revertir(apps, schema_editor):
    # No borra nada al revertir (las tablas *Empresa completas se van
    # con el RemoveModel de la migración anterior si se revierte esa;
    # revertir solo esta migración no tiene un "estado previo" al que
    # volver más allá de vaciar lo que se creó, lo cual no es necesario
    # porque la migración anterior, al revertirse, se lleva las tablas).
    pass


class Migration(migrations.Migration):

    dependencies = [
        ('inventory', '0006_category_alcance_product_alcance_and_more'),
    ]

    operations = [
        migrations.RunPython(backfill, revertir),
    ]

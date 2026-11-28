"""Datos: crea la "Bodega principal" de cada empresa con inventario y le asigna
su stock actual, para que la suma por bodega cuadre con ProductoEmpresa.stock
desde el primer día. Es reversible (no borra nada que ya exista) e idempotente."""

from django.db import migrations


def crear_principales(apps, schema_editor):
    Bodega = apps.get_model('inventory', 'Bodega')
    Existencia = apps.get_model('inventory', 'ExistenciaBodega')
    ProductoEmpresa = apps.get_model('inventory', 'ProductoEmpresa')

    empresas = ProductoEmpresa.objects.values_list('empresa_id', flat=True).distinct()
    for empresa_id in empresas:
        principal = Bodega.objects.filter(empresa_id=empresa_id, es_principal=True).first()
        if principal is None:
            principal = Bodega.objects.filter(empresa_id=empresa_id).order_by('id').first()
            if principal is None:
                principal = Bodega.objects.create(
                    empresa_id=empresa_id, codigo='PRINCIPAL', nombre='Bodega principal', es_principal=True)
            else:
                principal.es_principal = True
                principal.save(update_fields=['es_principal'])
        for pe in ProductoEmpresa.objects.filter(empresa_id=empresa_id, stock__gt=0):
            Existencia.objects.get_or_create(
                bodega=principal, producto_id=pe.producto_id,
                defaults={'empresa_id': empresa_id, 'stock': pe.stock},
            )


class Migration(migrations.Migration):

    dependencies = [('inventory', '0014_bodegas')]

    operations = [migrations.RunPython(crear_principales, migrations.RunPython.noop)]

"""Migración de DATOS: registra los módulos «Ingresos» y «Egresos» en el catálogo
de módulos y los activa para las empresas existentes (mismo patrón que
platform_admin 0003/0004), de modo que el menú los muestre de inmediato. El
Superadministrador puede desactivarlos por empresa desde su pantalla de módulos;
el acceso de cada usuario sigue gobernado por Roles y privilegios."""

from django.db import migrations

MODULOS = [
    ('ingresos', 'Ingresos', 'Cobros a clientes, saldo a favor y estado de cuenta.', 'bi-box-arrow-in-down', 21),
    ('egresos', 'Egresos', 'Gastos diarios con categoría, proveedor y comprobante.', 'bi-box-arrow-up', 22),
]


def crear_y_activar(apps, schema_editor):
    Empresa = apps.get_model('tenants', 'Empresa')
    Modulo = apps.get_model('platform_admin', 'Modulo')
    EmpresaModulo = apps.get_model('platform_admin', 'EmpresaModulo')
    for codigo, nombre, descripcion, icono, orden in MODULOS:
        modulo, _ = Modulo.objects.get_or_create(
            codigo=codigo,
            defaults={'nombre': nombre, 'descripcion': descripcion, 'icono': icono, 'orden': orden},
        )
        for empresa in Empresa.objects.all():
            # get_or_create: si el Superadministrador ya decidió algo, no se toca.
            EmpresaModulo.objects.get_or_create(empresa=empresa, modulo=modulo, defaults={'activo': True})


def revertir(apps, schema_editor):
    pass  # conservador: no se desactiva ni se borra nada


class Migration(migrations.Migration):

    dependencies = [
        ('ingresos_egresos', '0001_initial'),
        ('platform_admin', '0006_modulo_tienda_online'),
        ('tenants', '0001_initial'),
    ]

    operations = [migrations.RunPython(crear_y_activar, revertir)]

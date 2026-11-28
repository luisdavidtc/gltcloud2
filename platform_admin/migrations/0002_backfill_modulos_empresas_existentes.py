"""
Migración de DATOS (no de esquema) — Fase D.

Motivo: a partir de esta fase, `templates/base.html` oculta del menú
lateral cada sección (Ventas, Inventario, Clientes, Proveedores, Caja,
Reportes, Servicio Técnico) si el módulo correspondiente no está activo
para la empresa (`platform_admin.EmpresaModulo`). Pero `Modulo` y
`EmpresaModulo` son tablas de la Fase A que, hasta ahora, ninguna
empresa tenía pobladas — ni siquiera la única empresa que ya existía
antes de la Fase C, que sigue operando con todas esas secciones
visibles y funcionando con normalidad.

Sin este backfill, esa empresa (y cualquier otra que el
Superadministrador todavía no haya tocado desde "Administrar módulos")
se quedaría de un día para otro sin ver nada en el menú — justo lo que
la regla del proyecto prohíbe ("no romper funcionalidad existente").

Por eso: a toda `Empresa` que hoy tenga **cero** filas de
`EmpresaModulo` (es decir, que el Superadministrador nunca ha tocado su
configuración de módulos) se le activan los módulos que corresponden a
las secciones que el ERP ya le mostraba de por sí. A cualquier empresa
que ya tenga aunque sea una fila de `EmpresaModulo` (porque el
Superadministrador ya la configuró a propósito desde el panel) esta
migración no la toca en absoluto — se respeta esa decisión explícita,
sea cual sea.

También crea las filas de `Modulo` necesarias si todavía no existen
(no depende de que `seed_modulos` se haya corrido antes) usando el
modelo histórico de la migración, no el modelo real — práctica estándar
de Django para que esta migración siga funcionando igual aunque el
modelo cambie en el futuro.
"""

from django.db import migrations

MODULOS_BASE_ERP = (
    ('inventario', 'Inventario', 'bi-box-seam', 0),
    ('ventas', 'Ventas', 'bi-cart-check', 2),
    ('caja', 'Caja', 'bi-cash-coin', 3),
    ('clientes', 'Clientes', 'bi-people', 4),
    ('proveedores', 'Proveedores', 'bi-truck', 5),
    ('reparaciones', 'Reparaciones', 'bi-tools', 6),
    ('reportes', 'Reportes', 'bi-graph-up', 16),
)


def activar_modulos_base_en_empresas_sin_configurar(apps, schema_editor):
    Empresa = apps.get_model('tenants', 'Empresa')
    Modulo = apps.get_model('platform_admin', 'Modulo')
    EmpresaModulo = apps.get_model('platform_admin', 'EmpresaModulo')

    modulos_base = []
    for codigo, nombre, icono, orden in MODULOS_BASE_ERP:
        modulo, _ = Modulo.objects.get_or_create(
            codigo=codigo, defaults={'nombre': nombre, 'icono': icono, 'orden': orden},
        )
        modulos_base.append(modulo)

    empresas_sin_configurar = Empresa.objects.exclude(
        id__in=EmpresaModulo.objects.values_list('empresa_id', flat=True)
    )
    for empresa in empresas_sin_configurar:
        EmpresaModulo.objects.bulk_create([
            EmpresaModulo(empresa=empresa, modulo=modulo, activo=True)
            for modulo in modulos_base
        ])


def revertir(apps, schema_editor):
    # Conservador a propósito, mismo criterio que el resto de backfills
    # del proyecto: no se deshace la activación (sería indistinguible de
    # una activación real que el Superadministrador haya hecho después
    # coincidiendo con estos mismos módulos), solo se permite que
    # `migrate` retroceda sin error.
    pass


class Migration(migrations.Migration):

    dependencies = [
        ('platform_admin', '0001_initial'),
        ('tenants', '0001_initial'),
    ]

    operations = [
        migrations.RunPython(activar_modulos_base_en_empresas_sin_configurar, revertir),
    ]

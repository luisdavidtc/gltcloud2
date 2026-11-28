"""
Migración de DATOS (no de esquema).

Causa raíz del bug reportado ("Contabilidad no aparece en el menú / no
se puede acceder"): `templates/base.html` solo muestra el enlace de
Contabilidad si `'contabilidad' in modulos_activos_codigos`, y ese set
se calcula a partir de `EmpresaModulo` (ver `core/modulos.py`). La app
`accounting` y su integración con `security` (OTP) ya estaban
completamente construidas (dashboard, permisos, decoradores,
`ModuloProtegido` sembrado en `security/migrations/0002_seed_modulos.py`
con `requiere_token=True`), y `seed_modulos` ya crea el catálogo
`Modulo(codigo='contabilidad')` — pero **nada** creaba nunca la fila
`EmpresaModulo` correspondiente para ninguna empresa. Sin esa fila, el
menú no muestra el enlace y, si se entra por URL directa, el decorador
`@requiere_modulo('contabilidad')` en `accounting/views.py` deniega el
acceso (`PermissionDenied`) antes incluso de llegar al paso del OTP.

Mismo patrón que `0003_activar_compras_para_todas_las_empresas`: se
activa el módulo para **todas** las empresas, incluidas las que ya
tienen `EmpresaModulo` configurado explícitamente por el
Superadministrador (a diferencia de `0002_backfill...`, que solo toca
empresas sin configurar). Es seguro hacerlo así de forma forzada
porque activar `contabilidad` no expone datos de negocio: la Fase 1 de
`accounting` no tiene modelos propios todavía, solo el Dashboard con
tarjetas "Próximamente"; y el acceso real sigue protegido por
`contabilidad_required` (rol Administrador/Contador) y por el OTP de
`security`. Cuando el módulo tenga lógica y datos reales, activar o
desactivar Contabilidad por empresa debe volver a ser una decisión
explícita del Superadministrador, y esta migración no debe usarse como
plantilla para eso.
"""

from django.db import migrations


def activar_contabilidad_en_todas_las_empresas(apps, schema_editor):
    Empresa = apps.get_model('tenants', 'Empresa')
    Modulo = apps.get_model('platform_admin', 'Modulo')
    EmpresaModulo = apps.get_model('platform_admin', 'EmpresaModulo')

    modulo_contabilidad, _ = Modulo.objects.get_or_create(
        codigo='contabilidad',
        defaults={'nombre': 'Contabilidad', 'icono': 'bi-calculator', 'orden': 9},
    )

    for empresa in Empresa.objects.all():
        EmpresaModulo.objects.update_or_create(
            empresa=empresa, modulo=modulo_contabilidad,
            defaults={'activo': True},
        )


def revertir(apps, schema_editor):
    # Conservador a propósito, igual que el resto de backfills del
    # proyecto: no se desactiva nada al revertir la migración.
    pass


class Migration(migrations.Migration):

    dependencies = [
        ('platform_admin', '0003_activar_compras_para_todas_las_empresas'),
        ('tenants', '0001_initial'),
    ]

    operations = [
        migrations.RunPython(activar_contabilidad_en_todas_las_empresas, revertir),
    ]

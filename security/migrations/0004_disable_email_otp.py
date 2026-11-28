"""
Reemplazo del segundo factor: TOTP (accounts) en vez de verificación
por correo (security). Ver CAMBIOS_2FA_TOTP.md en la raíz del proyecto
para el detalle completo de esta decisión.

Esta es una migración de DATOS, no de esquema: pone `requiere_token`
en `False` en todos los `ModuloProtegido` existentes (incluyendo
Contabilidad, que era el único con `True`, sembrado por
`0002_seed_modulos`). El propio código de `security/views.py`
(`gate`) y `security/decorators.py` (`requiere_acceso_seguro`) ya
verifican `requiere_verificacion()` antes de pedir cualquier código:
con `requiere_token=False`, esa comprobación siempre da `False` y el
usuario pasa directo, sin que nunca se envíe ni se pida un correo.

Se elige apagar el flujo por datos, en vez de borrar el modelo
`SecurityToken`, las vistas o las plantillas de `security`, para:
  1. No perder el historial de auditoría ya generado
     (`SecurityAccessLog`), que sigue disponible desde el admin y las
     pantallas de "Auditoría" / "Historial" de la app `security`.
  2. Que la migración sea reversible sin pérdida de datos
     (`reverse_code` vuelve a activar el estado antiguo tal como
     estaba).
  3. No romper una futura reactivación manual desde el admin si algún
     día se necesitara volver a exigir una verificación adicional para
     un módulo puntual (la infraestructura queda intacta, solo
     inactiva).
"""

from django.db import migrations


def desactivar_verificacion_por_correo(apps, schema_editor):
    ModuloProtegido = apps.get_model('security', 'ModuloProtegido')
    ModuloProtegido.objects.filter(requiere_token=True).update(requiere_token=False)


def restaurar_verificacion_por_correo(apps, schema_editor):
    """Reversa: solo restaura 'contabilidad' a requiere_token=True,
    que era el único módulo protegido antes de esta migración (ver
    `0002_seed_modulos.py`)."""
    ModuloProtegido = apps.get_model('security', 'ModuloProtegido')
    ModuloProtegido.objects.filter(codigo='contabilidad').update(requiere_token=True)


class Migration(migrations.Migration):

    dependencies = [
        ('security', '0003_alter_securityaccesslog_resultado'),
    ]

    operations = [
        migrations.RunPython(desactivar_verificacion_por_correo, restaurar_verificacion_por_correo),
    ]

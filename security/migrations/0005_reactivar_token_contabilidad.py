"""
Reactiva `requiere_token=True` para el módulo `contabilidad`, y solo
para ese módulo (el resto sigue en `False`, tal como quedó en
`0004_disable_email_otp`).

Motivo (pedido explícito, ver conversación sobre el botón "Cerrar
módulo de Contabilidad"): ese botón borra la `SecurityAuthorization`
vigente del usuario para el módulo (`security.views.cerrar_modulo`),
pero con `requiere_token=False` esa autorización nunca se vuelve a
exigir — `requiere_verificacion()` da `False` de entrada y el usuario
entra directo, sin que el botón tenga ningún efecto visible. Con esta
migración, después de "Cerrar módulo de Contabilidad" el usuario
vuelve a ver la pantalla de verificación (`security/gate.html`) la
próxima vez que entre a Contabilidad — el comportamiento que se pidió.

El 2FA por TOTP (`accounts`) sigue exactamente igual, sin tocarse: es
un segundo factor a nivel de toda la cuenta, en el login; este token
es aparte, a nivel de módulo, y ahora vuelve a aplicar únicamente a
Contabilidad, igual que en el seed original
(`0002_seed_modulos.py`) antes de que `0004_disable_email_otp` lo
apagara junto con el resto.

Se implementa por dato (no se toca el modelo) para que sea reversible
sin pérdida de información, mismo criterio que `0004`.
"""

from django.db import migrations


def reactivar_token_contabilidad(apps, schema_editor):
    ModuloProtegido = apps.get_model('security', 'ModuloProtegido')
    ModuloProtegido.objects.filter(codigo='contabilidad').update(requiere_token=True)


def desactivar_token_contabilidad(apps, schema_editor):
    ModuloProtegido = apps.get_model('security', 'ModuloProtegido')
    ModuloProtegido.objects.filter(codigo='contabilidad').update(requiere_token=False)


class Migration(migrations.Migration):

    dependencies = [
        ('security', '0004_disable_email_otp'),
    ]

    operations = [
        migrations.RunPython(reactivar_token_contabilidad, desactivar_token_contabilidad),
    ]

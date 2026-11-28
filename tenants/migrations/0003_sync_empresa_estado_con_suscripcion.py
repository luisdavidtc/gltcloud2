"""
Corrige empresas cuyo `Empresa.estado` (el badge "Prueba gratuita" /
"Activa" / etc. de la ficha en /superadmin/) quedó desactualizado
respecto al estado real de su última `Suscripcion` — bug que existía en
`platform_admin.views.empresa_cambiar_plan`: se podía marcar la
suscripción como "Activa" sin que la empresa dejara de mostrar "Prueba
gratuita", porque ese campo solo lo tocaban las acciones de
Suspender/Reactivar. Esa vista ya se corrigió (ver
`platform_admin/views.py`); esta migración solo pone al día los datos
que ya existían antes de la corrección. No reversible con datos exactos
(no hay forma de saber cuál era el estado "antes" del que tenía cada
empresa en el momento de esta migración), así que la reversa es un
no-op documentado.
"""

from django.db import migrations

MAPA_ESTADO_SUSCRIPCION_A_EMPRESA = {
    'prueba': 'prueba',
    'activa': 'activa',
    'vencida': 'suspendida',
    'cancelada': 'cancelada',
}


def sincronizar_estado_empresa(apps, schema_editor):
    Empresa = apps.get_model('tenants', 'Empresa')
    Suscripcion = apps.get_model('tenants', 'Suscripcion')

    for empresa in Empresa.objects.all():
        ultima = Suscripcion.objects.filter(empresa=empresa).order_by('-fecha_creacion').first()
        if not ultima:
            continue
        nuevo_estado = MAPA_ESTADO_SUSCRIPCION_A_EMPRESA.get(ultima.estado)
        if nuevo_estado and nuevo_estado != empresa.estado:
            empresa.estado = nuevo_estado
            empresa.save(update_fields=['estado'])


def no_reversible(apps, schema_editor):
    """No-op deliberado: no se puede reconstruir con certeza el estado
    que tenía cada empresa antes de esta corrección de datos."""
    pass


class Migration(migrations.Migration):

    dependencies = [
        ('tenants', '0002_plan_modulos'),
    ]

    operations = [
        migrations.RunPython(sincronizar_estado_empresa, no_reversible),
    ]

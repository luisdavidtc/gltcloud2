from django.db import migrations


def asignar_dueno_inicial(apps, schema_editor):
    """Evita que ninguna empresa se quede sin Dueño al estrenar Roles y
    privilegios: en cada empresa sin Dueño, el administrador más antiguo
    queda marcado como Dueño. El resto de administradores no cambia (pasan
    a ser 'Administrador', configurable). Se puede corregir después desde
    Usuarios o con `manage.py asignar_dueno <usuario>`."""
    CustomUser = apps.get_model('accounts', 'CustomUser')
    empresas = (
        CustomUser.objects.filter(role='admin', is_superuser=False, empresa__isnull=False)
        .values_list('empresa_id', flat=True).distinct()
    )
    for empresa_id in empresas:
        if CustomUser.objects.filter(empresa_id=empresa_id, role='admin', es_dueno=True).exists():
            continue
        primero = (
            CustomUser.objects.filter(empresa_id=empresa_id, role='admin', is_superuser=False)
            .order_by('date_joined', 'id').first()
        )
        if primero is not None:
            primero.es_dueno = True
            primero.save(update_fields=['es_dueno'])


class Migration(migrations.Migration):

    dependencies = [('accounts', '0009_privilegios')]

    operations = [migrations.RunPython(asignar_dueno_inicial, migrations.RunPython.noop)]

import secrets

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


def generar_qr_existentes(apps, schema_editor):
    Mesa = apps.get_model('gastronomia', 'MesaSalon')
    for mesa in Mesa.objects.filter(qr_token='').iterator():
        mesa.qr_token = secrets.token_urlsafe(32)
        mesa.save(update_fields=['qr_token'])


class Migration(migrations.Migration):
    dependencies = [
        ('gastronomia', '0009_token_reserva_cobro'),
        ('tenants', '0017_asistente_glt'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField('mesasalon', 'qr_token', models.CharField(blank=True, default='', max_length=64)),
        migrations.AddField('mesasalon', 'qr_pausada_hasta', models.DateTimeField(blank=True, null=True)),
        migrations.AddField('mesasalon', 'qr_rechazos', models.PositiveSmallIntegerField(default=0)),
        migrations.AddField('mesasalon', 'mesero_asignado', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='mesas_gastronomicas_asignadas', to=settings.AUTH_USER_MODEL)),
        migrations.RunPython(generar_qr_existentes, migrations.RunPython.noop),
        migrations.AlterField('mesasalon', 'qr_token', models.CharField(blank=True, default='', max_length=64, unique=True)),
        migrations.AddField('pedidosalon', 'origen_qr', models.BooleanField(default=False)),
        migrations.AddField('lineasalon', 'estado_qr', models.CharField(choices=[('confirmada', 'Confirmada'), ('pendiente', 'Por confirmar'), ('rechazada', 'Rechazada')], default='confirmada', max_length=12)),
        migrations.AddField('lineasalon', 'motivo_rechazo_qr', models.CharField(blank=True, max_length=150)),
        migrations.AddField('lineasalon', 'qr_confirmada_en', models.DateTimeField(blank=True, null=True)),
        migrations.AddField('lineasalon', 'creada', models.DateTimeField(auto_now_add=True)),
        migrations.AddField('lineasalon', 'qr_confirmada_por', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='lineas_qr_confirmadas', to=settings.AUTH_USER_MODEL)),
        migrations.RemoveConstraint('pedidosalon', 'gastro_un_pedido_activo_por_mesa'),
        migrations.AddConstraint('pedidosalon', models.UniqueConstraint(condition=models.Q(('estado__in', ('abierto', 'cuenta')), ('mesa__isnull', False), ('origen_qr', False)), fields=('mesa',), name='gastro_un_pedido_activo_por_mesa')),
        migrations.CreateModel(
            name='ConfiguracionMenuDigital',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('activo', models.BooleanField(default=False)),
                ('max_unidades_por_persona', models.PositiveSmallIntegerField(default=4)),
                ('max_pedidos_sin_confirmar', models.PositiveSmallIntegerField(default=2)),
                ('alerta_confirmacion_segundos', models.PositiveSmallIntegerField(default=300)),
                ('mensaje_bienvenida', models.CharField(blank=True, max_length=250)),
                ('empresa', models.OneToOneField(on_delete=django.db.models.deletion.CASCADE, related_name='menu_digital', to='tenants.empresa')),
            ],
            options={'constraints': [
                models.CheckConstraint(condition=models.Q(('max_unidades_por_persona__gte', 1)), name='gastro_qr_limite_unidades_positivo'),
                models.CheckConstraint(condition=models.Q(('max_pedidos_sin_confirmar__gte', 1)), name='gastro_qr_limite_pendientes_positivo'),
            ]},
        ),
        migrations.CreateModel(
            name='ClienteSalonQR',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('sesion_digest', models.CharField(max_length=64)),
                ('nombre', models.CharField(max_length=60)),
                ('comensales', models.PositiveSmallIntegerField(default=1)),
                ('creado', models.DateTimeField(auto_now_add=True)),
                ('actividad', models.DateTimeField(auto_now=True)),
                ('empresa', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to='tenants.empresa')),
                ('mesa', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='clientes_qr', to='gastronomia.mesasalon')),
                ('pedido', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='clientes_qr', to='gastronomia.pedidosalon')),
            ],
            options={'constraints': [models.UniqueConstraint(fields=('mesa', 'sesion_digest'), name='gastro_qr_sesion_mesa_unica')]},
        ),
        migrations.AddField('lineasalon', 'cliente_qr', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='lineas', to='gastronomia.clientesalonqr')),
        migrations.CreateModel(
            name='SolicitudUnionQR',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('estado', models.CharField(choices=[('pendiente', 'Por responder'), ('aceptada', 'Aceptada'), ('rechazada', 'Rechazada')], default='pendiente', max_length=12)),
                ('creada', models.DateTimeField(auto_now_add=True)),
                ('respondida', models.DateTimeField(blank=True, null=True)),
                ('desde', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='solicitudes_enviadas', to='gastronomia.clientesalonqr')),
                ('hacia', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='solicitudes_recibidas', to='gastronomia.clientesalonqr')),
            ],
            options={'constraints': [models.UniqueConstraint(condition=models.Q(('estado', 'pendiente')), fields=('desde', 'hacia'), name='gastro_qr_union_pendiente_unica')]},
        ),
        migrations.CreateModel(
            name='AvisoMesaQR',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('tipo', models.CharField(choices=[('mesero', 'Llamar al mesero'), ('cuenta', 'Pedir la cuenta')], max_length=12)),
                ('creada', models.DateTimeField(auto_now_add=True)),
                ('atendida', models.DateTimeField(blank=True, null=True)),
                ('cliente', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, to='gastronomia.clientesalonqr')),
                ('mesa', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='avisos_qr', to='gastronomia.mesasalon')),
                ('pedido', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.CASCADE, related_name='avisos_qr', to='gastronomia.pedidosalon')),
                ('atendida_por', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, to=settings.AUTH_USER_MODEL)),
            ],
            options={'indexes': [models.Index(fields=['mesa', 'tipo', 'creada'], name='gastro_qr_aviso_mesa_idx')]},
        ),
        migrations.CreateModel(
            name='AccionMenuQR',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('cliente_digest', models.CharField(max_length=64)),
                ('ip_digest', models.CharField(max_length=64)),
                ('accion', models.CharField(max_length=16)),
                ('creada', models.DateTimeField(auto_now_add=True)),
                ('mesa', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='acciones_qr', to='gastronomia.mesasalon')),
            ],
            options={'indexes': [
                models.Index(fields=['mesa', 'creada'], name='gastro_qr_accion_mesa_idx'),
                models.Index(fields=['cliente_digest', 'creada'], name='gastro_qr_accion_cliente_idx'),
            ]},
        ),
    ]

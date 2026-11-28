# Generated manually for Equipo, RepairIntervention, GarantiaServicio + RepairOrder.equipo_registrado + CANCELADO

from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        ('repairs', '0009_repairorder_equipo_ux'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name='Equipo',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('tipo', models.CharField(help_text='Ej: Celular, Tablet, Laptop', max_length=80, verbose_name='Tipo')),
                ('marca', models.CharField(blank=True, max_length=80, verbose_name='Marca')),
                ('modelo', models.CharField(blank=True, max_length=80, verbose_name='Modelo')),
                ('color', models.CharField(blank=True, max_length=60, verbose_name='Color')),
                ('numero_serie', models.CharField(blank=True, db_index=True, max_length=80, verbose_name='Número de serie')),
                ('imei', models.CharField(blank=True, db_index=True, max_length=60, verbose_name='IMEI 1')),
                ('imei2', models.CharField(blank=True, max_length=60, verbose_name='IMEI 2')),
                ('caracteristicas', models.TextField(blank=True, verbose_name='Características')),
                ('foto', models.ImageField(blank=True, null=True, upload_to='servicio/equipos/%Y/%m/', verbose_name='Fotografía')),
                ('estado', models.CharField(choices=[('activo', 'Activo'), ('en_reparacion', 'En reparación'), ('entregado', 'Entregado'), ('fuera_servicio', 'Fuera de servicio')], db_index=True, default='activo', max_length=20, verbose_name='Estado')),
                ('notas', models.TextField(blank=True, verbose_name='Notas')),
                ('creado', models.DateTimeField(auto_now_add=True)),
                ('actualizado', models.DateTimeField(auto_now=True)),
                ('cliente', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='equipos', to='clients.client')),
                ('empresa', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='equipos', to='tenants.empresa')),
                ('venta_origen', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='equipos_registrados', to='sales.sale', verbose_name='Venta de origen')),
            ],
            options={
                'verbose_name': 'Equipo',
                'verbose_name_plural': 'Equipos',
                'ordering': ['-creado'],
            },
        ),
        migrations.CreateModel(
            name='RepairIntervention',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('estado_anterior', models.CharField(blank=True, max_length=25)),
                ('estado_nuevo', models.CharField(blank=True, max_length=25)),
                ('nota', models.TextField(verbose_name='Nota / seguimiento')),
                ('fecha', models.DateTimeField(auto_now_add=True)),
                ('orden', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='intervenciones', to='repairs.repairorder')),
                ('usuario', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='intervenciones_servicio', to=settings.AUTH_USER_MODEL)),
            ],
            options={
                'verbose_name': 'Intervención',
                'verbose_name_plural': 'Intervenciones',
                'ordering': ['-fecha'],
            },
        ),
        migrations.CreateModel(
            name='GarantiaServicio',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('origen', models.CharField(choices=[('servicio', 'Servicio técnico'), ('venta', 'Venta de equipo'), ('repuesto', 'Repuesto'), ('otro', 'Otro')], default='servicio', max_length=20)),
                ('fecha_inicio', models.DateField(verbose_name='Inicio')),
                ('fecha_vencimiento', models.DateField(verbose_name='Vencimiento')),
                ('cobertura', models.CharField(blank=True, max_length=200, verbose_name='Cobertura')),
                ('condiciones', models.TextField(blank=True, verbose_name='Condiciones')),
                ('estado', models.CharField(choices=[('activa', 'Activa'), ('reclamada', 'Reclamada'), ('aprobada', 'Reclamo aprobado'), ('rechazada', 'Reclamo rechazado'), ('anulada', 'Anulada'), ('vencida', 'Vencida')], db_index=True, default='activa', max_length=20)),
                ('reclamo_detalle', models.TextField(blank=True, verbose_name='Detalle del reclamo')),
                ('reclamo_resolucion', models.TextField(blank=True, verbose_name='Resolución del reclamo')),
                ('reclamo_fecha', models.DateTimeField(blank=True, null=True)),
                ('creada', models.DateTimeField(auto_now_add=True)),
                ('actualizada', models.DateTimeField(auto_now=True)),
                ('cliente', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='garantias_servicio', to='clients.client')),
                ('creada_por', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='garantias_servicio_creadas', to=settings.AUTH_USER_MODEL)),
                ('empresa', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='garantias_servicio', to='tenants.empresa')),
                ('equipo', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='garantias', to='repairs.equipo')),
                ('orden', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='garantias', to='repairs.repairorder')),
                ('venta', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='garantias_servicio', to='sales.sale')),
            ],
            options={
                'verbose_name': 'Garantía de servicio',
                'verbose_name_plural': 'Garantías de servicio',
                'ordering': ['fecha_vencimiento', '-creada'],
            },
        ),
        migrations.AddField(
            model_name='repairorder',
            name='equipo_registrado',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='ordenes', to='repairs.equipo', verbose_name='Equipo registrado'),
        ),
        migrations.AlterField(
            model_name='repairorder',
            name='estado',
            field=models.CharField(choices=[('recibido', 'Recibido'), ('diagnostico', 'En diagnóstico'), ('esperando_repuestos', 'Esperando repuestos'), ('en_reparacion', 'En reparación'), ('reparado', 'Reparado'), ('entregado', 'Entregado'), ('cancelado', 'Cancelado')], default='recibido', max_length=25, verbose_name='Estado'),
        ),
        migrations.AddConstraint(
            model_name='equipo',
            constraint=models.UniqueConstraint(condition=models.Q(('numero_serie__gt', '')), fields=('empresa', 'numero_serie'), name='uniq_equipo_serie_empresa'),
        ),
        migrations.AddConstraint(
            model_name='equipo',
            constraint=models.UniqueConstraint(condition=models.Q(('imei__gt', '')), fields=('empresa', 'imei'), name='uniq_equipo_imei_empresa'),
        ),
    ]

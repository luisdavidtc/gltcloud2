import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    initial = True

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ('tenants', '0001_initial'),
    ]

    operations = [
        migrations.CreateModel(
            name='Modulo',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('codigo', models.SlugField(max_length=40, unique=True, verbose_name='Código')),
                ('nombre', models.CharField(max_length=80, verbose_name='Nombre')),
                ('descripcion', models.TextField(blank=True, verbose_name='Descripción')),
                ('icono', models.CharField(
                    blank=True, max_length=40,
                    help_text='Clase de Bootstrap Icons, ej. "bi-box-seam" (opcional, solo visual).',
                    verbose_name='Ícono',
                )),
                ('disponible', models.BooleanField(
                    default=True,
                    help_text='Si se desmarca, deja de ofrecerse para nuevas activaciones sin afectar a las empresas que ya lo tienen.',
                    verbose_name='Disponible para asignar',
                )),
                ('orden', models.PositiveIntegerField(default=0, verbose_name='Orden de visualización')),
            ],
            options={
                'verbose_name': 'Módulo',
                'verbose_name_plural': 'Módulos',
                'ordering': ['orden', 'nombre'],
            },
        ),
        migrations.CreateModel(
            name='EmpresaModulo',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('activo', models.BooleanField(default=True, verbose_name='Activo')),
                ('fecha_activacion', models.DateTimeField(auto_now_add=True, verbose_name='Fecha de activación')),
                ('activado_por', models.ForeignKey(
                    blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL,
                    related_name='modulos_activados', to=settings.AUTH_USER_MODEL, verbose_name='Activado por',
                )),
                ('empresa', models.ForeignKey(
                    on_delete=django.db.models.deletion.CASCADE, related_name='modulos_activos',
                    to='tenants.empresa', verbose_name='Empresa',
                )),
                ('modulo', models.ForeignKey(
                    on_delete=django.db.models.deletion.PROTECT, related_name='empresas',
                    to='platform_admin.modulo', verbose_name='Módulo',
                )),
            ],
            options={
                'verbose_name': 'Módulo activado',
                'verbose_name_plural': 'Módulos activados por empresa',
                'ordering': ['empresa__nombre_comercial', 'modulo__orden'],
                'unique_together': {('empresa', 'modulo')},
            },
        ),
        migrations.CreateModel(
            name='ConsentimientoAceptado',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('tipo', models.CharField(
                    choices=[
                        ('terminos', 'Términos y condiciones'),
                        ('tratamiento_datos', 'Política de tratamiento de datos'),
                        ('contrato_saas', 'Contrato SaaS'),
                    ],
                    max_length=20, verbose_name='Documento aceptado',
                )),
                ('version', models.CharField(
                    blank=True, max_length=20,
                    help_text='Opcional: identificador de versión del documento aceptado (ej. "2026-01").',
                    verbose_name='Versión del documento',
                )),
                ('fecha_hora', models.DateTimeField(auto_now_add=True, verbose_name='Fecha y hora')),
                ('direccion_ip', models.GenericIPAddressField(blank=True, null=True, verbose_name='Dirección IP')),
                ('empresa', models.ForeignKey(
                    on_delete=django.db.models.deletion.CASCADE, related_name='consentimientos',
                    to='tenants.empresa', verbose_name='Empresa',
                )),
                ('usuario', models.ForeignKey(
                    blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL,
                    related_name='consentimientos_aceptados', to=settings.AUTH_USER_MODEL,
                    verbose_name='Usuario que aceptó',
                )),
            ],
            options={
                'verbose_name': 'Consentimiento aceptado',
                'verbose_name_plural': 'Consentimientos aceptados',
                'ordering': ['-fecha_hora'],
            },
        ),
        migrations.CreateModel(
            name='AccesoSoporte',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('motivo', models.TextField(verbose_name='Motivo del acceso')),
                ('fecha_hora_inicio', models.DateTimeField(auto_now_add=True, verbose_name='Inicio')),
                ('fecha_hora_fin', models.DateTimeField(blank=True, null=True, verbose_name='Fin')),
                ('empresa', models.ForeignKey(
                    on_delete=django.db.models.deletion.CASCADE, related_name='accesos_soporte',
                    to='tenants.empresa', verbose_name='Empresa',
                )),
                ('usuario_soporte', models.ForeignKey(
                    blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL,
                    related_name='accesos_soporte_realizados', to=settings.AUTH_USER_MODEL,
                    verbose_name='Usuario de soporte',
                )),
            ],
            options={
                'verbose_name': 'Acceso de soporte',
                'verbose_name_plural': 'Accesos de soporte',
                'ordering': ['-fecha_hora_inicio'],
            },
        ),
        migrations.CreateModel(
            name='RegistroAuditoria',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('accion', models.CharField(
                    help_text='Descripción corta y legible de la acción, ej. "Desactivó el módulo Compras".',
                    max_length=120, verbose_name='Acción',
                )),
                ('modelo', models.CharField(
                    blank=True, help_text='Ej. "tenants.Empresa" (opcional, para acciones que no correspondan a un modelo puntual).',
                    max_length=100, verbose_name='Modelo afectado',
                )),
                ('objeto_id', models.CharField(blank=True, max_length=50, verbose_name='ID del objeto afectado')),
                ('valor_anterior', models.JSONField(blank=True, null=True, verbose_name='Valor anterior')),
                ('valor_nuevo', models.JSONField(blank=True, null=True, verbose_name='Valor nuevo')),
                ('fecha_hora', models.DateTimeField(auto_now_add=True, verbose_name='Fecha y hora')),
                ('empresa', models.ForeignKey(
                    blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL,
                    related_name='eventos_auditoria', to='tenants.empresa',
                    help_text='Vacío si la acción fue a nivel de plataforma y no de una empresa puntual (ej. editar el catálogo de módulos).',
                    verbose_name='Empresa',
                )),
                ('usuario', models.ForeignKey(
                    blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL,
                    related_name='eventos_auditoria', to=settings.AUTH_USER_MODEL, verbose_name='Usuario',
                )),
            ],
            options={
                'verbose_name': 'Registro de auditoría',
                'verbose_name_plural': 'Registros de auditoría',
                'ordering': ['-fecha_hora'],
            },
        ),
    ]

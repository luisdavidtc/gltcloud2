import django.db.models.deletion
import django.utils.timezone
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    initial = True

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name='Empresa',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('nombre_comercial', models.CharField(max_length=150, verbose_name='Nombre comercial')),
                ('razon_social', models.CharField(blank=True, max_length=200, verbose_name='Razón social')),
                ('nit', models.CharField(max_length=30, unique=True, verbose_name='NIT')),
                ('direccion', models.CharField(blank=True, max_length=200, verbose_name='Dirección')),
                ('ciudad', models.CharField(blank=True, max_length=100, verbose_name='Ciudad')),
                ('departamento', models.CharField(blank=True, max_length=100, verbose_name='Departamento')),
                ('pais', models.CharField(default='Colombia', max_length=100, verbose_name='País')),
                ('telefono', models.CharField(blank=True, max_length=30, verbose_name='Teléfono')),
                ('whatsapp', models.CharField(blank=True, max_length=30, verbose_name='WhatsApp')),
                ('email', models.EmailField(blank=True, max_length=254, verbose_name='Email')),
                ('logo', models.ImageField(blank=True, null=True, upload_to='tenants/logos/', verbose_name='Logo')),
                ('moneda', models.CharField(
                    default='COP', max_length=10,
                    help_text='Código ISO de la moneda (ej. COP, USD, MXN).',
                    verbose_name='Moneda',
                )),
                ('zona_horaria', models.CharField(
                    default='America/Bogota', max_length=50,
                    help_text='Nombre de zona horaria de la base de datos tz (ej. America/Bogota).',
                    verbose_name='Zona horaria',
                )),
                ('estado', models.CharField(
                    choices=[
                        ('prueba', 'Prueba gratuita'), ('activa', 'Activa'),
                        ('suspendida', 'Suspendida'), ('cancelada', 'Cancelada'),
                    ],
                    default='prueba', max_length=12, verbose_name='Estado',
                )),
                ('slug', models.SlugField(blank=True, max_length=60, unique=True, verbose_name='Identificador (slug)')),
                ('fecha_creacion', models.DateTimeField(auto_now_add=True, verbose_name='Fecha de creación')),
            ],
            options={
                'verbose_name': 'Empresa',
                'verbose_name_plural': 'Empresas',
                'ordering': ['nombre_comercial'],
            },
        ),
        migrations.CreateModel(
            name='Plan',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('codigo', models.CharField(
                    choices=[
                        ('prueba', 'Prueba gratuita'), ('basico', 'Básico'),
                        ('profesional', 'Profesional'), ('empresarial', 'Empresarial'),
                    ],
                    max_length=15, unique=True, verbose_name='Plan',
                )),
                ('nombre_comercial', models.CharField(blank=True, max_length=60, verbose_name='Nombre a mostrar')),
                ('precio_mensual', models.DecimalField(
                    decimal_places=2, default=0, max_digits=12,
                    help_text='Informativo por ahora: todavía no hay cobros (ver Fase 5).',
                    verbose_name='Precio mensual',
                )),
                ('max_usuarios', models.PositiveIntegerField(
                    blank=True, null=True, help_text='Vacío = sin límite.', verbose_name='Máximo de usuarios',
                )),
                ('max_facturas_mes', models.PositiveIntegerField(
                    blank=True, null=True, help_text='Vacío = sin límite.',
                    verbose_name='Máximo de facturas por mes',
                )),
                ('duracion_prueba_dias', models.PositiveIntegerField(
                    default=15, help_text='Solo aplica al plan de prueba.',
                    verbose_name='Duración de la prueba gratuita (días)',
                )),
                ('activo', models.BooleanField(default=True, verbose_name='Disponible para nuevos registros')),
            ],
            options={
                'verbose_name': 'Plan',
                'verbose_name_plural': 'Planes',
                'ordering': ['precio_mensual'],
            },
        ),
        migrations.CreateModel(
            name='Suscripcion',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('estado', models.CharField(
                    choices=[
                        ('prueba', 'En prueba'), ('activa', 'Activa'),
                        ('vencida', 'Vencida'), ('cancelada', 'Cancelada'),
                    ],
                    default='prueba', max_length=12, verbose_name='Estado',
                )),
                ('fecha_inicio', models.DateTimeField(default=django.utils.timezone.now, verbose_name='Fecha de inicio')),
                ('fecha_fin', models.DateTimeField(
                    blank=True, null=True,
                    help_text='Fin de la prueba o del período pagado. Vacío = sin fecha definida todavía.',
                    verbose_name='Fecha de fin',
                )),
                ('fecha_creacion', models.DateTimeField(auto_now_add=True, verbose_name='Fecha de creación')),
                ('creada_por', models.ForeignKey(
                    blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL,
                    related_name='suscripciones_creadas', to=settings.AUTH_USER_MODEL, verbose_name='Creada por',
                )),
                ('empresa', models.ForeignKey(
                    on_delete=django.db.models.deletion.CASCADE, related_name='suscripciones',
                    to='tenants.empresa', verbose_name='Empresa',
                )),
                ('plan', models.ForeignKey(
                    on_delete=django.db.models.deletion.PROTECT, related_name='suscripciones',
                    to='tenants.plan', verbose_name='Plan',
                )),
            ],
            options={
                'verbose_name': 'Suscripción',
                'verbose_name_plural': 'Suscripciones',
                'ordering': ['-fecha_creacion'],
            },
        ),
    ]

"""
Fase L (ver tenants/PLAN_CATALOGO_MAESTRO_MULTIEMPRESA.md): agrega
`Empresa.es_principal` y el modelo `EmpresaAcceso`. Paso 1 de 2 —
aditivo puro, sin tocar datos existentes.
"""

from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        ('tenants', '0003_sync_empresa_estado_con_suscripcion'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name='empresa',
            name='es_principal',
            field=models.BooleanField(
                default=False,
                help_text=(
                    'Solo una empresa del sistema puede ser la principal a la vez '
                    '(se controla en Empresa.save(), no con un índice único parcial, '
                    'para que funcione igual en SQLite y PostgreSQL). Únicamente la '
                    'empresa principal puede crear catálogo maestro compartido '
                    '(alcance "seleccionadas"/"todas") e iniciar transferencias de '
                    'inventario entre empresas.'
                ),
                verbose_name='Empresa principal',
            ),
        ),
        migrations.CreateModel(
            name='EmpresaAcceso',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('fecha_otorgado', models.DateTimeField(auto_now_add=True, verbose_name='Fecha de otorgamiento')),
                ('empresa', models.ForeignKey(
                    on_delete=django.db.models.deletion.CASCADE, related_name='usuarios_con_acceso',
                    to='tenants.empresa', verbose_name='Empresa',
                )),
                ('otorgado_por', models.ForeignKey(
                    blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL,
                    related_name='+', to=settings.AUTH_USER_MODEL, verbose_name='Otorgado por',
                )),
                ('usuario', models.ForeignKey(
                    on_delete=django.db.models.deletion.CASCADE, related_name='accesos_empresa',
                    to=settings.AUTH_USER_MODEL, verbose_name='Usuario',
                )),
            ],
            options={
                'verbose_name': 'Acceso a empresa',
                'verbose_name_plural': 'Accesos a empresas',
                'ordering': ['-fecha_otorgado'],
                'unique_together': {('usuario', 'empresa')},
            },
        ),
    ]

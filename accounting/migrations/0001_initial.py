# Generated manually for accounting plan de cuentas / configuración

import django.db.models.deletion
from decimal import Decimal
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    initial = True

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ('tenants', '__first__'),
    ]

    operations = [
        migrations.CreateModel(
            name='CuentaContable',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('codigo', models.CharField(db_index=True, max_length=20, verbose_name='Código')),
                ('nombre', models.CharField(max_length=200, verbose_name='Nombre')),
                ('descripcion', models.TextField(blank=True, verbose_name='Descripción')),
                ('clase', models.CharField(choices=[('1', '1 · Activo'), ('2', '2 · Pasivo'), ('3', '3 · Patrimonio'), ('4', '4 · Ingresos'), ('5', '5 · Gastos'), ('6', '6 · Costos de ventas'), ('7', '7 · Costos de producción o de operación'), ('8', '8 · Cuentas de orden deudoras'), ('9', '9 · Cuentas de orden acreedoras')], db_index=True, max_length=1, verbose_name='Clase')),
                ('naturaleza', models.CharField(choices=[('debito', 'Débito'), ('credito', 'Crédito')], max_length=10, verbose_name='Naturaleza')),
                ('tipo', models.CharField(choices=[('balance', 'Balance (activo / pasivo / patrimonio)'), ('resultado', 'Resultado (ingresos / gastos / costos)'), ('orden', 'Cuentas de orden')], default='balance', max_length=12, verbose_name='Tipo')),
                ('nivel', models.PositiveSmallIntegerField(default=1, help_text='1=clase, 2=grupo, 3=cuenta, 4=subcuenta, 5=auxiliar…', verbose_name='Nivel')),
                ('acepta_movimiento', models.BooleanField(default=False, help_text='Solo las cuentas de último nivel (auxiliares) deben aceptar asientos.', verbose_name='Acepta movimiento')),
                ('es_sistema', models.BooleanField(default=False, help_text='Cuentas sembradas del PUC base; no se eliminan.', verbose_name='Cuenta de sistema')),
                ('activa', models.BooleanField(db_index=True, default=True, verbose_name='Activa')),
                ('orden', models.PositiveIntegerField(default=0, verbose_name='Orden')),
                ('fecha_creacion', models.DateTimeField(auto_now_add=True)),
                ('fecha_actualizacion', models.DateTimeField(auto_now=True)),
                ('creado_por', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to=settings.AUTH_USER_MODEL)),
                ('empresa', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='cuentas_contables', to='tenants.empresa')),
                ('padre', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='hijos', to='accounting.cuentacontable', verbose_name='Cuenta padre')),
            ],
            options={
                'verbose_name': 'Cuenta contable',
                'verbose_name_plural': 'Cuentas contables',
                'ordering': ['codigo'],
            },
        ),
        migrations.CreateModel(
            name='PeriodoContable',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('anio', models.PositiveSmallIntegerField(verbose_name='Año')),
                ('mes', models.PositiveSmallIntegerField(verbose_name='Mes')),
                ('fecha_inicio', models.DateField(verbose_name='Fecha inicio')),
                ('fecha_fin', models.DateField(verbose_name='Fecha fin')),
                ('estado', models.CharField(choices=[('abierto', 'Abierto'), ('cerrado', 'Cerrado'), ('bloqueado', 'Bloqueado')], db_index=True, default='abierto', max_length=12, verbose_name='Estado')),
                ('fecha_cierre', models.DateTimeField(blank=True, null=True)),
                ('observaciones', models.TextField(blank=True)),
                ('fecha_creacion', models.DateTimeField(auto_now_add=True)),
                ('cerrado_por', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to=settings.AUTH_USER_MODEL)),
                ('empresa', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='periodos_contables', to='tenants.empresa')),
            ],
            options={
                'verbose_name': 'Período contable',
                'verbose_name_plural': 'Períodos contables',
                'ordering': ['-anio', '-mes'],
            },
        ),
        migrations.CreateModel(
            name='ConfiguracionContable',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('moneda', models.CharField(default='COP', max_length=3, verbose_name='Moneda')),
                ('decimales', models.PositiveSmallIntegerField(default=0, verbose_name='Decimales monetarios')),
                ('anio_fiscal_inicio', models.PositiveSmallIntegerField(default=1, help_text='1 = enero (año calendario). En Colombia suele ser 1.', verbose_name='Mes de inicio del ejercicio fiscal')),
                ('exigir_periodo_abierto', models.BooleanField(default=True, verbose_name='Exigir período abierto para asientos')),
                ('permitir_asientos_futuros', models.BooleanField(default=False, verbose_name='Permitir asientos en fechas futuras')),
                ('numeracion_asientos_automatica', models.BooleanField(default=True, verbose_name='Numeración automática de asientos')),
                ('prefijo_asiento', models.CharField(default='AS', max_length=10, verbose_name='Prefijo de asientos')),
                ('siguiente_numero_asiento', models.PositiveIntegerField(default=1, verbose_name='Siguiente número de asiento')),
                ('notas', models.TextField(blank=True, verbose_name='Notas internas')),
                ('fecha_actualizacion', models.DateTimeField(auto_now=True)),
                ('actualizado_por', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to=settings.AUTH_USER_MODEL)),
                ('cuenta_banco', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to='accounting.cuentacontable', verbose_name='Cuenta bancaria principal')),
                ('cuenta_caja', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to='accounting.cuentacontable', verbose_name='Cuenta de caja general')),
                ('cuenta_clientes', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to='accounting.cuentacontable', verbose_name='Cuentas por cobrar (clientes)')),
                ('cuenta_costo_ventas', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to='accounting.cuentacontable', verbose_name='Costo de ventas')),
                ('cuenta_ingresos_ventas', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to='accounting.cuentacontable', verbose_name='Ingresos por ventas')),
                ('cuenta_iva_descontable', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to='accounting.cuentacontable', verbose_name='IVA descontable (crédito fiscal)')),
                ('cuenta_iva_generado', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to='accounting.cuentacontable', verbose_name='IVA generado (por pagar)')),
                ('cuenta_proveedores', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to='accounting.cuentacontable', verbose_name='Cuentas por pagar (proveedores)')),
                ('cuenta_retencion_fuente', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to='accounting.cuentacontable', verbose_name='Retención en la fuente por pagar')),
                ('empresa', models.OneToOneField(on_delete=django.db.models.deletion.CASCADE, related_name='config_contable', to='tenants.empresa')),
            ],
            options={
                'verbose_name': 'Configuración contable',
                'verbose_name_plural': 'Configuraciones contables',
            },
        ),
        migrations.CreateModel(
            name='ImpuestoContable',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('tipo', models.CharField(choices=[('iva', 'IVA'), ('retefuente', 'Retención en la fuente'), ('reteiva', 'Retención de IVA'), ('reteica', 'Retención de ICA'), ('ica', 'ICA'), ('otro', 'Otro')], max_length=15, verbose_name='Tipo')),
                ('codigo', models.CharField(max_length=20, verbose_name='Código')),
                ('nombre', models.CharField(max_length=120, verbose_name='Nombre')),
                ('tarifa', models.DecimalField(decimal_places=3, default=Decimal('0'), max_digits=7, verbose_name='Tarifa (%)')),
                ('base_minima', models.DecimalField(decimal_places=2, default=Decimal('0'), help_text='Base gravable mínima a partir de la cual aplica (UVT o valor).', max_digits=14, verbose_name='Base mínima')),
                ('activo', models.BooleanField(default=True, verbose_name='Activo')),
                ('es_sistema', models.BooleanField(default=False, verbose_name='De sistema')),
                ('orden', models.PositiveSmallIntegerField(default=0)),
                ('fecha_creacion', models.DateTimeField(auto_now_add=True)),
                ('cuenta_contable', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='impuestos', to='accounting.cuentacontable', verbose_name='Cuenta contable asociada')),
                ('empresa', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='impuestos_contables', to='tenants.empresa')),
            ],
            options={
                'verbose_name': 'Impuesto contable',
                'verbose_name_plural': 'Impuestos contables',
                'ordering': ['tipo', 'orden', 'nombre'],
            },
        ),
        migrations.AddConstraint(
            model_name='cuentacontable',
            constraint=models.UniqueConstraint(fields=('empresa', 'codigo'), name='unica_cuenta_codigo_por_empresa'),
        ),
        migrations.AddIndex(
            model_name='cuentacontable',
            index=models.Index(fields=['empresa', 'clase', 'activa'], name='accounting__empresa_clase_idx'),
        ),
        migrations.AddIndex(
            model_name='cuentacontable',
            index=models.Index(fields=['empresa', 'codigo'], name='accounting__empresa_codigo_idx'),
        ),
        migrations.AddConstraint(
            model_name='periodocontable',
            constraint=models.UniqueConstraint(fields=('empresa', 'anio', 'mes'), name='unico_periodo_contable_empresa_anio_mes'),
        ),
        migrations.AddConstraint(
            model_name='impuestocontable',
            constraint=models.UniqueConstraint(fields=('empresa', 'codigo'), name='unico_impuesto_codigo_por_empresa'),
        ),
    ]

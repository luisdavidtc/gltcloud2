from decimal import Decimal
import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('accounting', '0001_initial'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ('company', '0010_movimiento_metodo_pago'),
    ]

    operations = [
        migrations.CreateModel(
            name='AsientoContable',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('numero', models.PositiveIntegerField(verbose_name='Número')),
                ('numero_completo', models.CharField(blank=True, db_index=True, max_length=30, verbose_name='Número completo')),
                ('fecha', models.DateField(db_index=True, verbose_name='Fecha')),
                ('tipo', models.CharField(choices=[('manual', 'Manual'), ('automatico', 'Automático'), ('apertura', 'Apertura'), ('cierre', 'Cierre'), ('ajuste', 'Ajuste'), ('comprobante', 'Desde comprobante')], default='manual', max_length=15)),
                ('estado', models.CharField(choices=[('borrador', 'Borrador'), ('contabilizado', 'Contabilizado'), ('anulado', 'Anulado')], db_index=True, default='borrador', max_length=15)),
                ('concepto', models.CharField(max_length=255, verbose_name='Concepto')),
                ('referencia', models.CharField(blank=True, max_length=80, verbose_name='Referencia')),
                ('origen', models.CharField(choices=[('manual', 'Manual'), ('venta', 'Venta'), ('compra', 'Compra'), ('gasto', 'Gasto / egreso'), ('ingreso', 'Ingreso de cliente'), ('tesoreria', 'Tesorería / bancos'), ('nomina', 'Nómina'), ('comprobante', 'Comprobante contable'), ('otro', 'Otro')], db_index=True, default='manual', max_length=15)),
                ('origen_modelo', models.CharField(blank=True, db_index=True, max_length=80)),
                ('origen_id', models.PositiveIntegerField(blank=True, db_index=True, null=True)),
                ('total_debito', models.DecimalField(decimal_places=2, default=Decimal('0'), max_digits=16)),
                ('total_credito', models.DecimalField(decimal_places=2, default=Decimal('0'), max_digits=16)),
                ('fecha_contabilizacion', models.DateTimeField(blank=True, null=True)),
                ('fecha_anulacion', models.DateTimeField(blank=True, null=True)),
                ('motivo_anulacion', models.CharField(blank=True, max_length=255)),
                ('fecha_creacion', models.DateTimeField(auto_now_add=True)),
                ('fecha_actualizacion', models.DateTimeField(auto_now=True)),
                ('anulado_por', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to=settings.AUTH_USER_MODEL)),
                ('asiento_reverso', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='reversa_de', to='accounting.asientocontable')),
                ('contabilizado_por', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to=settings.AUTH_USER_MODEL)),
                ('creado_por', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to=settings.AUTH_USER_MODEL)),
                ('empresa', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='asientos_contables', to='tenants.empresa')),
                ('periodo', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='asientos', to='accounting.periodocontable')),
            ],
            options={'verbose_name': 'Asiento contable', 'verbose_name_plural': 'Asientos contables', 'ordering': ['-fecha', '-numero']},
        ),
        migrations.CreateModel(
            name='LineaAsiento',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('debito', models.DecimalField(decimal_places=2, default=Decimal('0'), max_digits=16)),
                ('credito', models.DecimalField(decimal_places=2, default=Decimal('0'), max_digits=16)),
                ('descripcion', models.CharField(blank=True, max_length=255)),
                ('orden', models.PositiveSmallIntegerField(default=0)),
                ('asiento', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='lineas', to='accounting.asientocontable')),
                ('cuenta', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='lineas_asiento', to='accounting.cuentacontable')),
            ],
            options={'verbose_name': 'Línea de asiento', 'verbose_name_plural': 'Líneas de asiento', 'ordering': ['orden', 'id']},
        ),
        migrations.CreateModel(
            name='ComprobanteContable',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('tipo', models.CharField(choices=[('ingreso', 'Comprobante de ingreso'), ('egreso', 'Comprobante de egreso'), ('diario', 'Comprobante de diario'), ('nota', 'Nota contable')], db_index=True, max_length=12)),
                ('numero', models.PositiveIntegerField(verbose_name='Número')),
                ('numero_completo', models.CharField(blank=True, db_index=True, max_length=30)),
                ('fecha', models.DateField(db_index=True)),
                ('concepto', models.CharField(max_length=255)),
                ('tercero_nombre', models.CharField(blank=True, max_length=200, verbose_name='Tercero')),
                ('tercero_documento', models.CharField(blank=True, max_length=40, verbose_name='NIT / documento')),
                ('valor', models.DecimalField(decimal_places=2, default=Decimal('0'), max_digits=16)),
                ('estado', models.CharField(choices=[('borrador', 'Borrador'), ('contabilizado', 'Contabilizado'), ('anulado', 'Anulado')], db_index=True, default='borrador', max_length=15)),
                ('fecha_creacion', models.DateTimeField(auto_now_add=True)),
                ('observaciones', models.TextField(blank=True)),
                ('asiento', models.OneToOneField(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='comprobante', to='accounting.asientocontable')),
                ('creado_por', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to=settings.AUTH_USER_MODEL)),
                ('empresa', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='comprobantes_contables', to='tenants.empresa')),
            ],
            options={'verbose_name': 'Comprobante contable', 'verbose_name_plural': 'Comprobantes contables', 'ordering': ['-fecha', '-numero']},
        ),
        migrations.CreateModel(
            name='LineaComprobante',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('debito', models.DecimalField(decimal_places=2, default=Decimal('0'), max_digits=16)),
                ('credito', models.DecimalField(decimal_places=2, default=Decimal('0'), max_digits=16)),
                ('descripcion', models.CharField(blank=True, max_length=255)),
                ('orden', models.PositiveSmallIntegerField(default=0)),
                ('comprobante', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='lineas', to='accounting.comprobantecontable')),
                ('cuenta', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='+', to='accounting.cuentacontable')),
            ],
            options={'ordering': ['orden', 'id']},
        ),
        migrations.CreateModel(
            name='ExtractoBancario',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('fecha_inicio', models.DateField()),
                ('fecha_fin', models.DateField()),
                ('saldo_inicial', models.DecimalField(decimal_places=2, default=Decimal('0'), max_digits=16)),
                ('saldo_final', models.DecimalField(decimal_places=2, default=Decimal('0'), max_digits=16)),
                ('estado', models.CharField(choices=[('borrador', 'Borrador'), ('en_proceso', 'En conciliación'), ('conciliado', 'Conciliado'), ('anulado', 'Anulado')], db_index=True, default='borrador', max_length=12)),
                ('notas', models.TextField(blank=True)),
                ('fecha_conciliacion', models.DateTimeField(blank=True, null=True)),
                ('fecha_creacion', models.DateTimeField(auto_now_add=True)),
                ('conciliado_por', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to=settings.AUTH_USER_MODEL)),
                ('creado_por', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to=settings.AUTH_USER_MODEL)),
                ('empresa', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='extractos_bancarios', to='tenants.empresa')),
                ('metodo_pago', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='extractos', to='company.paymentmethod')),
            ],
            options={'verbose_name': 'Extracto bancario', 'verbose_name_plural': 'Extractos bancarios', 'ordering': ['-fecha_fin', '-id']},
        ),
        migrations.CreateModel(
            name='LineaExtracto',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('fecha', models.DateField(db_index=True)),
                ('referencia', models.CharField(blank=True, max_length=80)),
                ('descripcion', models.CharField(max_length=255)),
                ('valor', models.DecimalField(decimal_places=2, max_digits=16)),
                ('conciliado', models.BooleanField(db_index=True, default=False)),
                ('fecha_conciliacion', models.DateTimeField(blank=True, null=True)),
                ('orden', models.PositiveIntegerField(default=0)),
                ('extracto', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='lineas', to='accounting.extractobancario')),
                ('linea_asiento', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='conciliaciones', to='accounting.lineaasiento')),
                ('movimiento_tesoreria', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='conciliaciones_extracto', to='company.movimientometodopago')),
            ],
            options={'verbose_name': 'Línea de extracto', 'verbose_name_plural': 'Líneas de extracto', 'ordering': ['fecha', 'orden', 'id']},
        ),
        migrations.AddConstraint(
            model_name='asientocontable',
            constraint=models.UniqueConstraint(fields=('empresa', 'numero'), name='unico_asiento_numero_por_empresa'),
        ),
        migrations.AddConstraint(
            model_name='comprobantecontable',
            constraint=models.UniqueConstraint(fields=('empresa', 'tipo', 'numero'), name='unico_comprobante_tipo_numero_empresa'),
        ),
    ]

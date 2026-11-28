import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    """Paso 1 de 2 (seguro y reversible) de introducir métodos de pago
    configurables por empresa desde Configuración → Métodos de pago
    (reemplaza la lista fija que vivía en `sales.Sale.MetodoPago`).

    Solo crea la tabla; no toca `sales.Sale` ni `sales.SalePayment`. Ver
    el paso 2 (`0008_backfill_metodos_pago`, siembra el catálogo inicial
    por empresa existente) y la migración de `sales` que cambia
    `SalePayment.metodo_pago` de texto fijo a FK a este modelo.
    """

    dependencies = [
        ('company', '0006_backfill_empresa'),
    ]

    operations = [
        migrations.CreateModel(
            name='PaymentMethod',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('nombre', models.CharField(max_length=100, verbose_name='Nombre')),
                (
                    'codigo',
                    models.SlugField(
                        help_text='Identificador interno (sin espacios ni tildes). Se genera solo a partir del nombre si se deja en blanco.',
                        max_length=50, verbose_name='Código',
                    ),
                ),
                (
                    'icono',
                    models.CharField(
                        blank=True, max_length=10,
                        help_text='Emoji o símbolo corto mostrado en los botones del modal de pago (opcional).',
                        verbose_name='Ícono',
                    ),
                ),
                (
                    'afecta_caja',
                    models.BooleanField(
                        default=False,
                        help_text='Indica si este método representa entrada de efectivo físico (ej. Efectivo). Solo debería marcarse en métodos realmente en billetes/monedas.',
                        verbose_name='Afecta caja',
                    ),
                ),
                ('activo', models.BooleanField(default=True, verbose_name='Activo')),
                ('orden', models.PositiveIntegerField(default=0, verbose_name='Orden')),
                ('fecha_creacion', models.DateTimeField(auto_now_add=True, verbose_name='Fecha de creación')),
                (
                    'company',
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE, related_name='metodos_pago',
                        to='company.company', verbose_name='Empresa',
                    ),
                ),
            ],
            options={
                'verbose_name': 'Método de pago',
                'verbose_name_plural': 'Métodos de pago',
                'ordering': ['orden', 'nombre'],
            },
        ),
        migrations.AddConstraint(
            model_name='paymentmethod',
            constraint=models.UniqueConstraint(
                fields=('company', 'codigo'), name='unico_codigo_metodo_pago_por_empresa',
            ),
        ),
    ]

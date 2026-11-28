# Integración Gasto ↔ Nómina electrónica

import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('ingresos_egresos', '0002_modulos_ingresos_egresos'),
        ('nomina', '0001_initial'),
    ]

    operations = [
        migrations.AddField(
            model_name='gasto',
            name='empleado',
            field=models.ForeignKey(
                blank=True, null=True, on_delete=django.db.models.deletion.PROTECT,
                related_name='gastos', to='nomina.empleado', verbose_name='Empleado',
            ),
        ),
        migrations.AddField(
            model_name='gasto',
            name='tipo_gasto_nomina',
            field=models.CharField(
                blank=True, choices=[
                    ('anticipo', 'Anticipo de nómina'),
                    ('adelanto', 'Adelanto de nómina'),
                    ('liquidacion', 'Liquidación de nómina'),
                    ('otro', 'Otro pago a empleado'),
                ], default='', max_length=15, verbose_name='Tipo gasto nómina',
            ),
        ),
    ]

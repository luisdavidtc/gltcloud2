from django.db import migrations, models


class Migration(migrations.Migration):
    """Rediseño UX/UI de Servicio Técnico: modal "+ Agregar equipo".

    Agrega los campos que pide el modal de información del dispositivo
    (color, IMEI 2, número de serie, patrón/PIN, accesorios entregados,
    estado físico) y el checklist rápido de recepción (pantalla, cámara,
    tapa, botones, micrófono, parlante). Todos son opcionales y con
    default seguro: las órdenes existentes no se ven afectadas.
    """

    dependencies = [
        ('repairs', '0008_empresa_required'),
    ]

    operations = [
        migrations.AlterField(
            model_name='repairorder',
            name='imei',
            field=models.CharField('IMEI 1 / Serial', max_length=60, blank=True),
        ),
        migrations.AddField(
            model_name='repairorder',
            name='color',
            field=models.CharField('Color', max_length=60, blank=True),
        ),
        migrations.AddField(
            model_name='repairorder',
            name='imei2',
            field=models.CharField('IMEI 2', max_length=60, blank=True),
        ),
        migrations.AddField(
            model_name='repairorder',
            name='numero_serie',
            field=models.CharField('Número de serie', max_length=80, blank=True),
        ),
        migrations.AddField(
            model_name='repairorder',
            name='patron_acceso',
            field=models.CharField(
                'Patrón / PIN / Contraseña', max_length=80, blank=True,
                help_text=(
                    'Dato sensible para desbloquear el equipo durante el diagnóstico. Solo '
                    'visible dentro del ERP, nunca en la factura ni en la consulta pública.'
                ),
            ),
        ),
        migrations.AddField(
            model_name='repairorder',
            name='accesorios_entregados',
            field=models.CharField(
                'Accesorios entregados', max_length=200, blank=True,
                help_text='Ej: Cargador original, funda, memoria SD...',
            ),
        ),
        migrations.AddField(
            model_name='repairorder',
            name='estado_fisico',
            field=models.CharField(
                'Estado físico', max_length=200, blank=True,
                help_text='Resumen corto del estado en que llegó el equipo, ej. "Pantalla quebrada".',
            ),
        ),
        migrations.AddField(
            model_name='repairorder',
            name='chk_pantalla',
            field=models.BooleanField('Pantalla', default=False),
        ),
        migrations.AddField(
            model_name='repairorder',
            name='chk_camara',
            field=models.BooleanField('Cámara', default=False),
        ),
        migrations.AddField(
            model_name='repairorder',
            name='chk_tapa',
            field=models.BooleanField('Tapa / Carcasa', default=False),
        ),
        migrations.AddField(
            model_name='repairorder',
            name='chk_botones',
            field=models.BooleanField('Botones', default=False),
        ),
        migrations.AddField(
            model_name='repairorder',
            name='chk_microfono',
            field=models.BooleanField('Micrófono', default=False),
        ),
        migrations.AddField(
            model_name='repairorder',
            name='chk_parlante',
            field=models.BooleanField('Parlante', default=False),
        ),
    ]

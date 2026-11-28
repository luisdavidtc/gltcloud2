from zoneinfo import ZoneInfo
from django.db import migrations, models
from django.utils import timezone


def backfill(apps, schema_editor):
    alias = schema_editor.connection.alias
    Empresa = apps.get_model('tenants', 'Empresa')
    zonas = dict(Empresa.objects.using(alias).values_list('pk', 'zona_horaria'))
    for model_name in ('CashSession', 'HistoricalCashSession'):
        Model = apps.get_model('cashregister', model_name)
        for row in Model.objects.using(alias).all().iterator():
            zone = ZoneInfo(zonas.get(row.empresa_id) or 'America/Bogota')
            fecha = row.fecha_apertura
            if timezone.is_naive(fecha):
                fecha = timezone.make_aware(fecha, zone)
            Model.objects.using(alias).filter(pk=row.pk).update(business_date=timezone.localtime(fecha, zone).date())


class Migration(migrations.Migration):
    dependencies = [('cashregister', '0009_alter_historicalcashmovement_compra_relacionada')]
    operations = []
    for model_name in ('cashsession', 'historicalcashsession'):
        operations += [
            migrations.AddField(model_name=model_name, name='business_date', field=models.DateField('Fecha de operación', null=True, db_index=True)),
            migrations.AddField(model_name=model_name, name='apertura_denominaciones', field=models.JSONField('Arqueo de apertura', default=dict, blank=True)),
            migrations.AddField(model_name=model_name, name='cierre_denominaciones', field=models.JSONField('Arqueo de cierre', default=dict, blank=True)),
            migrations.AddField(model_name=model_name, name='efectivo_esperado', field=models.DecimalField('Efectivo esperado', max_digits=12, decimal_places=2, null=True, blank=True)),
            migrations.AddField(model_name=model_name, name='efectivo_contado', field=models.DecimalField('Efectivo contado', max_digits=12, decimal_places=2, null=True, blank=True)),
            migrations.AddField(model_name=model_name, name='diferencia', field=models.DecimalField('Diferencia', max_digits=12, decimal_places=2, null=True, blank=True)),
            migrations.AddField(model_name=model_name, name='cierre_automatico', field=models.BooleanField('Cierre automático', default=False)),
            migrations.AddField(model_name=model_name, name='motivo_cierre', field=models.CharField('Motivo del cierre', max_length=150, blank=True)),
            migrations.AddField(model_name=model_name, name='cierre_automatico_detectado_en', field=models.DateTimeField('Detección del cierre automático', null=True, blank=True)),
        ]
    operations += [migrations.RunPython(backfill, migrations.RunPython.noop)]
    for model_name in ('cashsession', 'historicalcashsession'):
        operations += [migrations.AlterField(model_name=model_name, name='business_date', field=models.DateField('Fecha de operación', default=timezone.localdate, db_index=True))]
    operations += [
        migrations.RemoveConstraint(model_name='cashsession', name='unica_caja_abierta_por_usuario'),
        migrations.AddConstraint(model_name='cashsession', constraint=models.UniqueConstraint(fields=('usuario', 'empresa'), condition=models.Q(estado='abierta'), name='unica_caja_abierta_por_usuario_empresa')),
    ]

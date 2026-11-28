"""Paso 2 de 4: para cada `SalePayment` existente, resuelve el
`company.PaymentMethod` de la empresa de su venta cuyo `codigo`
coincide con el texto que traía el viejo `metodo_pago` (CharField), y
lo guarda en el campo nuevo `metodo_pago_fk` (ver migración 0015).

Los códigos de los métodos sembrados por
`company.migrations.0008_backfill_metodos_pago` son exactamente los
mismos que usaba el `Sale.MetodoPago` original, así que el cruce es
directo. Si por algún motivo faltara el método correspondiente para
alguna empresa (no debería pasar), esa fila se deja sin
`metodo_pago_fk` en vez de asociarla a un método equivocado; el paso 4
(migración 0019) fallaría en ese caso, dejando ver el problema en vez
de ocultarlo silenciosamente.
"""

from django.db import migrations


def migrar_metodo_pago(apps, schema_editor):
    SalePayment = apps.get_model('sales', 'SalePayment')
    PaymentMethod = apps.get_model('company', 'PaymentMethod')

    metodos_por_empresa = {}
    pagos = SalePayment.objects.select_related('venta').filter(metodo_pago_fk__isnull=True)
    for pago in pagos.iterator():
        empresa_id = pago.venta.empresa_id
        if empresa_id not in metodos_por_empresa:
            metodos_por_empresa[empresa_id] = {
                m.codigo: m for m in PaymentMethod.objects.filter(company__empresa_id=empresa_id)
            }
        metodo = metodos_por_empresa[empresa_id].get(pago.metodo_pago)
        if metodo is not None:
            pago.metodo_pago_fk = metodo
            pago.save(update_fields=['metodo_pago_fk'])


def revertir(apps, schema_editor):
    # Conservador a propósito, mismo criterio que el resto de backfills
    # del proyecto: no deshace la asignación, solo permite que
    # `migrate` retroceda sin error.
    pass


class Migration(migrations.Migration):

    dependencies = [
        ('sales', '0015_salepayment_metodo_pago_fk'),
    ]

    operations = [
        migrations.RunPython(migrar_metodo_pago, revertir),
    ]

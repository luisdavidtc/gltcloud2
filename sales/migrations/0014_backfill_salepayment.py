from django.db import migrations


def crear_pagos_historicos(apps, schema_editor):
    """A cada venta ya existente (cualquier estado, incluidas anuladas)
    se le crea una única línea en SalePayment que replica su
    `metodo_pago` y `total` de siempre.

    Así el histórico queda 100% compatible con el nuevo modelo: para
    estas ventas `Sale.pagos.count() == 1` (nunca aparecen como "pago
    mixto") y `cashregister.services.registrar_venta_en_caja` /
    `calcular_ventas_por_metodo`, que ahora leen `SalePayment` en vez de
    `Sale.metodo_pago` directamente, siguen sumando exactamente lo mismo
    que sumaban antes de este cambio para ventas antiguas.

    No se excluyen las ventas con total 0 o metodo_pago='mixto' (no
    debería haber ninguna con ese valor todavía, ya que recién se agregó
    en la migración 0012): se crea la línea igual, sin condiciones, para
    no dejar ninguna venta sin al menos un SalePayment.
    """
    Sale = apps.get_model('sales', 'Sale')
    SalePayment = apps.get_model('sales', 'SalePayment')

    pagos_a_crear = [
        SalePayment(venta=venta, metodo_pago=venta.metodo_pago, valor=venta.total)
        for venta in Sale.objects.all()
    ]
    SalePayment.objects.bulk_create(pagos_a_crear)


def eliminar_pagos_historicos(apps, schema_editor):
    """Reverso: borra únicamente los SalePayment (todas las ventas
    antiguas tenían exactamente uno, así que esto es seguro incluso si
    ya se crearon ventas nuevas con pagos mixtos después de aplicar esta
    migración -- se perdería su detalle de pago, pero es el reverso
    esperado de un backfill)."""
    SalePayment = apps.get_model('sales', 'SalePayment')
    SalePayment.objects.all().delete()


class Migration(migrations.Migration):

    dependencies = [
        ('sales', '0013_salepayment'),
    ]

    operations = [
        migrations.RunPython(crear_pagos_historicos, eliminar_pagos_historicos),
    ]

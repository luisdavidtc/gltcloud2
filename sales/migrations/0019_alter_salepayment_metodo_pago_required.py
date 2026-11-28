import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    """Paso final: ahora que todas las filas de `SalePayment` ya tienen
    su `metodo_pago` (FK a `company.PaymentMethod`) poblado por el
    backfill de la migración 0016, se quita `null=True` para que quede
    igual al estado definitivo descrito en `sales/models.py`.

    Si alguna fila hubiera quedado sin poblar (ver la nota de la
    migración 0016 sobre empresas sin el método correspondiente), esta
    migración falla en vez de dejar pasar datos inconsistentes: mejor
    detenerlo aquí, con el problema a la vista, que en producción.
    """

    dependencies = [
        ('sales', '0018_rename_metodo_pago_fk_salepayment_metodo_pago'),
    ]

    operations = [
        migrations.AlterField(
            model_name='salepayment',
            name='metodo_pago',
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name='pagos', to='company.paymentmethod', verbose_name='Método de pago',
                help_text='Nunca representa "Pago mixto": ese valor es solo un resumen a nivel de Sale.',
            ),
        ),
    ]

import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    """Paso 1 de 4 (seguro y reversible) de convertir `SalePayment.
    metodo_pago` de texto fijo (`Sale.MetodoPago.choices`) a una
    relación a `company.PaymentMethod` (métodos configurables por
    empresa, ver Configuración → Métodos de pago).

    Mismo patrón de 3 pasos que ya usa este proyecto para otros cambios
    de esquema (nullable -> backfill -> NOT NULL, ver el módulo
    `sales/models.py`): agrega el campo nuevo como nullable sin tocar
    todavía el campo viejo, para no bloquear el `migrate` con filas que
    aún no tienen dato. El backfill va en la migración 0016, por
    separado; el retiro del campo viejo y el cambio de nombre en las
    migraciones 0017 y 0018.
    """

    dependencies = [
        ('sales', '0014_backfill_salepayment'),
        ('company', '0008_backfill_metodos_pago'),
    ]

    operations = [
        migrations.AddField(
            model_name='salepayment',
            name='metodo_pago_fk',
            field=models.ForeignKey(
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name='pagos', to='company.paymentmethod', verbose_name='Método de pago',
            ),
        ),
    ]

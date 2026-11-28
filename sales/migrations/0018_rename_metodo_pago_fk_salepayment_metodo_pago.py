from django.db import migrations


class Migration(migrations.Migration):
    """Paso 4 de 4: renombra `metodo_pago_fk` a `metodo_pago` (el nombre
    definitivo del campo, ya como FK a `company.PaymentMethod`). El
    `related_name='pagos'` no cambia -se definió así desde la migración
    0015- así que `PaymentMethod.pagos` sigue apuntando a este campo sin
    interrupciones."""

    dependencies = [
        ('sales', '0017_remove_salepayment_metodo_pago'),
    ]

    operations = [
        migrations.RenameField(
            model_name='salepayment',
            old_name='metodo_pago_fk',
            new_name='metodo_pago',
        ),
    ]

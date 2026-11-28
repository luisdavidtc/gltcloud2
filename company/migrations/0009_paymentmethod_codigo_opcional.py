from django.db import migrations, models


class Migration(migrations.Migration):
    """Corrige un bug de la migración 0007: el campo `codigo` debía ser
    opcional desde el principio -el formulario y el `PaymentMethod.save()`
    ya lo auto-generan a partir del `nombre` cuando se deja en blanco
    (ver company/models.py)-, pero al faltarle `blank=True` el
    formulario lo exigía igual, bloqueando la creación de un método
    nuevo si el usuario seguía la ayuda en pantalla y lo dejaba vacío.
    """

    dependencies = [
        ('company', '0008_backfill_metodos_pago'),
    ]

    operations = [
        migrations.AlterField(
            model_name='paymentmethod',
            name='codigo',
            field=models.SlugField(
                blank=True, max_length=50,
                help_text='Identificador interno (sin espacios ni tildes). Se genera solo a partir del nombre si se deja en blanco.',
                verbose_name='Código',
            ),
        ),
    ]

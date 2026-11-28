from django.db import migrations, models


class Migration(migrations.Migration):
    """Agrega el Dígito de Verificación (DV) del NIT al cliente.

    Solo aplica a Persona Jurídica con tipo de identificación NIT (ver
    `Client.digito_verificacion` y la UI condicional en
    `clients/forms.py` / `templates/clients/client_form.html` /
    `templates/sales/sale_form.html`). Campo opcional (blank=True), sin
    backfill necesario: los clientes existentes quedan con DV vacío.
    """

    dependencies = [
        ('clients', '0005_client_datos_colombia_y_cupo'),
    ]

    operations = [
        migrations.AddField(
            model_name='client',
            name='digito_verificacion',
            field=models.CharField(
                'DV', max_length=1, blank=True,
                help_text='Dígito de verificación del NIT (solo aplica a Persona Jurídica con NIT).',
            ),
        ),
    ]

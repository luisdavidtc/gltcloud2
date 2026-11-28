from decimal import Decimal

from django.db import migrations, models


class Migration(migrations.Migration):
    """Mejoras funcionales del módulo de Ventas — modal de cliente y crédito.

    Agrega los campos que pide el modal de "Nuevo cliente" del POS
    (tipo de persona, tipo de identificación oficial de Colombia,
    celular, ciudad, observaciones) y el cupo de crédito usado por el
    modal de "Confirmar Venta" (límite_credito / saldo_utilizado).

    `apellido` pasa a ser opcional: en Persona Jurídica el nombre
    completo va todo en `nombre` (razón social) y `apellido` queda
    vacío (ver `Client.nombre_completo`). No se pierden datos: los
    clientes existentes conservan su nombre y apellido tal cual.

    Todos los campos nuevos tienen default seguro (blank/0) y no
    requieren backfill: los clientes existentes quedan como
    Persona Natural / Cédula de Ciudadanía por defecto, sin cupo de
    crédito asignado (0), que es el comportamiento anterior (crédito no
    existía como método de pago habilitado para clientes viejos).
    """

    dependencies = [
        ('clients', '0004_empresa_required'),
    ]

    operations = [
        migrations.AlterField(
            model_name='client',
            name='apellido',
            field=models.CharField(
                'Apellido', max_length=100, blank=True,
                help_text='Solo aplica a Persona Natural; se deja vacío en Persona Jurídica.',
            ),
        ),
        migrations.AlterField(
            model_name='client',
            name='nombre',
            field=models.CharField('Nombre o Razón Social', max_length=150),
        ),
        migrations.AlterField(
            model_name='client',
            name='documento',
            field=models.CharField('Documento', max_length=30),
        ),
        migrations.AddField(
            model_name='client',
            name='tipo_persona',
            field=models.CharField(
                'Tipo de persona', max_length=20,
                choices=[('natural', 'Persona Natural'), ('juridica', 'Persona Jurídica')],
                default='natural',
            ),
        ),
        migrations.AddField(
            model_name='client',
            name='tipo_identificacion',
            field=models.CharField(
                'Tipo de identificación', max_length=20,
                choices=[
                    ('registro_civil', 'Registro Civil'),
                    ('tarjeta_identidad', 'Tarjeta de Identidad'),
                    ('cedula_ciudadania', 'Cédula de Ciudadanía'),
                    ('cedula_extranjeria', 'Cédula de Extranjería'),
                    ('nit', 'NIT'),
                    ('pasaporte', 'Pasaporte'),
                    ('ppt', 'Permiso por Protección Temporal (PPT)'),
                    ('doc_extranjero', 'Documento de Identificación Extranjero'),
                ],
                default='cedula_ciudadania',
            ),
        ),
        migrations.AddField(
            model_name='client',
            name='celular',
            field=models.CharField('Celular', max_length=30, blank=True),
        ),
        migrations.AddField(
            model_name='client',
            name='ciudad',
            field=models.CharField('Ciudad', max_length=100, blank=True),
        ),
        migrations.AddField(
            model_name='client',
            name='observaciones',
            field=models.TextField('Observaciones', blank=True),
        ),
        migrations.AddField(
            model_name='client',
            name='limite_credito',
            field=models.DecimalField(
                'Límite de crédito', max_digits=14, decimal_places=2, default=Decimal('0'),
                help_text='Cupo máximo que se le permite dejar pendiente al vender a Crédito (0 = sin cupo).',
            ),
        ),
        migrations.AddField(
            model_name='client',
            name='saldo_utilizado',
            field=models.DecimalField(
                'Saldo utilizado', max_digits=14, decimal_places=2, default=Decimal('0'),
                help_text=(
                    'Se incrementa automáticamente al facturar una venta a Crédito y se '
                    'revierte al anularla (ver sales.views.sale_create y sale_void). '
                    'Cupo disponible = límite_credito - saldo_utilizado.'
                ),
            ),
        ),
    ]

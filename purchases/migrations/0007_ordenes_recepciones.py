# Migración escrita a mano. Va DESPUÉS de la 0006 (que ya figura aplicada en esta base).
#
# La 0006 quedó registrada como aplicada pero las tablas del intento anterior de
# órdenes de compra siguen físicamente en la base. Esta migración:
#   1) comprueba que esas tablas estén VACÍAS (si alguna tiene datos, se detiene sin
#      cambiar nada), y solo entonces las elimina;
#   2) crea las tablas nuevas de Órdenes de compra y Recepción de mercancía.
# No toca compras, ítems, cuentas por pagar, inventario ni ninguna otra tabla.
import django.db.models.deletion
from decimal import Decimal
from django.conf import settings
from django.db import migrations, models


TABLAS_ANTERIORES = (
    'purchases_itemrecepcion',
    'purchases_recepcionorden',
    'purchases_historialordencompra',
    'purchases_itemordencompra',
    'purchases_ordencompra',
    'purchases_consecutivodocumento',
)


def retirar_tablas_anteriores(apps, schema_editor):
    """Elimina las tablas del intento anterior SOLO si están vacías."""
    conn = schema_editor.connection
    q = conn.ops.quote_name
    with conn.cursor() as cur:
        existentes = set(conn.introspection.table_names(cur))
        for tabla in TABLAS_ANTERIORES:
            if tabla in existentes:
                cur.execute('SELECT COUNT(*) FROM %s' % q(tabla))
                if cur.fetchone()[0]:
                    raise RuntimeError(
                        'La tabla %s tiene datos; no se elimina nada. Migra esos datos antes de continuar.' % tabla)
        postgres = conn.vendor == 'postgresql'
        for tabla in TABLAS_ANTERIORES:
            if tabla in existentes:
                cur.execute('DROP TABLE %s%s' % (q(tabla), ' CASCADE' if postgres else ''))
        if 'purchases_compra' in existentes:
            if postgres:
                cur.execute('ALTER TABLE purchases_compra DROP COLUMN IF EXISTS orden_compra_id CASCADE')
            elif conn.vendor == 'sqlite':
                # SQLite no puede quitar una columna con FK; queda una columna vacía e inofensiva
                # (Django ya no la usa). Debe ser opcional para no romper las compras nuevas.
                cur.execute('PRAGMA table_info(purchases_compra)')
                for fila in cur.fetchall():
                    if fila[1] == 'orden_compra_id' and fila[3]:
                        raise RuntimeError('purchases_compra.orden_compra_id es obligatoria; revisar antes de migrar.')


class Migration(migrations.Migration):

    dependencies = [
        ('tenants', '0006_empresa_empresa_principal_empresaacceso_activo_and_more'),
        ('providers', '0008_backfill_disponibilidad_empresa'),
        ('inventory', '0016_kardex_costo_promedio_historico'),
        ('purchases', '0006_remove_historialordencompra_orden_and_more'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.RunPython(retirar_tablas_anteriores, migrations.RunPython.noop),
        migrations.CreateModel(
            name='ConsecutivoCompras',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('tipo', models.CharField(choices=[('OC', 'Orden de compra'), ('RM', 'Recepción de mercancía')], max_length=2)),
                ('ultimo', models.PositiveIntegerField(default=0)),
                ('empresa', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='+', to='tenants.empresa')),
            ],
            options={
                'verbose_name': 'Consecutivo de compras',
                'verbose_name_plural': 'Consecutivos de compras',
            },
        ),
        migrations.AddConstraint(
            model_name='consecutivocompras',
            constraint=models.UniqueConstraint(fields=('empresa', 'tipo'), name='unico_consecutivo_compras_por_tipo'),
        ),
        migrations.CreateModel(
            name='OrdenCompra',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('numero', models.CharField(editable=False, max_length=20, verbose_name='Número')),
                ('estado', models.CharField(choices=[('borrador', 'Borrador'), ('pendiente', 'Pendiente de aprobación'), ('aprobada', 'Aprobada'), ('parcial', 'Parcialmente recibida'), ('recibida', 'Recibida'), ('cancelada', 'Cancelada')], db_index=True, default='borrador', max_length=12, verbose_name='Estado')),
                ('forma_pago', models.CharField(choices=[('contado', 'Contado'), ('credito', 'Crédito')], default='contado', max_length=10, verbose_name='Forma de pago prevista')),
                ('fecha', models.DateTimeField(auto_now_add=True, verbose_name='Fecha de emisión')),
                ('fecha_esperada', models.DateField(blank=True, null=True, verbose_name='Entrega esperada')),
                ('subtotal', models.DecimalField(decimal_places=2, default=0, max_digits=14, verbose_name='Subtotal')),
                ('descuento_porcentaje', models.DecimalField(decimal_places=2, default=0, max_digits=5, verbose_name='Descuento (%)')),
                ('descuento_valor', models.DecimalField(decimal_places=2, default=0, max_digits=14, verbose_name='Descuento ($)')),
                ('iva_porcentaje', models.DecimalField(decimal_places=2, default=Decimal('19.00'), max_digits=5, verbose_name='IVA (%)')),
                ('iva_valor', models.DecimalField(decimal_places=2, default=0, max_digits=14, verbose_name='IVA ($)')),
                ('total', models.DecimalField(decimal_places=2, default=0, max_digits=14, verbose_name='Total')),
                ('observaciones', models.TextField(blank=True, verbose_name='Observaciones')),
                ('fecha_aprobacion', models.DateTimeField(blank=True, null=True, verbose_name='Fecha de aprobación')),
                ('fecha_cancelacion', models.DateTimeField(blank=True, null=True, verbose_name='Fecha de cancelación')),
                ('motivo_cancelacion', models.CharField(blank=True, max_length=255, verbose_name='Motivo de cancelación')),
                ('aprobado_por', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='ordenes_compra_aprobadas', to=settings.AUTH_USER_MODEL, verbose_name='Aprobado por')),
                ('bodega', models.ForeignKey(blank=True, help_text='Vacío = bodega principal de la empresa.', null=True, on_delete=django.db.models.deletion.PROTECT, related_name='ordenes_compra', to='inventory.bodega', verbose_name='Bodega de destino')),
                ('cancelado_por', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='ordenes_compra_canceladas', to=settings.AUTH_USER_MODEL, verbose_name='Cancelado por')),
                ('creado_por', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='ordenes_compra_creadas', to=settings.AUTH_USER_MODEL, verbose_name='Creado por')),
                ('empresa', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='ordenes_compra', to='tenants.empresa', verbose_name='Empresa')),
                ('proveedor', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='ordenes_compra', to='providers.proveedor', verbose_name='Proveedor')),
            ],
            options={
                'verbose_name': 'Orden de compra',
                'verbose_name_plural': 'Órdenes de compra',
                'ordering': ['-fecha', '-id'],
            },
        ),
        migrations.AddConstraint(
            model_name='ordencompra',
            constraint=models.UniqueConstraint(fields=('empresa', 'numero'), name='unica_orden_compra_numero_por_empresa'),
        ),
        migrations.CreateModel(
            name='ItemOrdenCompra',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('cantidad', models.PositiveIntegerField(default=1, verbose_name='Cantidad ordenada')),
                ('cantidad_recibida', models.PositiveIntegerField(default=0, help_text='Unidades aceptadas en recepciones confirmadas (las dañadas o devueltas no cuentan).', verbose_name='Cantidad recibida')),
                ('costo_unitario', models.DecimalField(decimal_places=2, default=0, max_digits=12, verbose_name='Costo unitario')),
                ('descuento', models.DecimalField(decimal_places=2, default=0, max_digits=12, verbose_name='Descuento ($)')),
                ('subtotal', models.DecimalField(decimal_places=2, default=0, max_digits=14, verbose_name='Subtotal')),
                ('orden', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='items', to='purchases.ordencompra', verbose_name='Orden')),
                ('producto', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='ordenes_compra_items', to='inventory.product', verbose_name='Producto')),
            ],
            options={
                'verbose_name': 'Ítem de orden de compra',
                'verbose_name_plural': 'Ítems de orden de compra',
                'ordering': ['id'],
            },
        ),
        migrations.CreateModel(
            name='RecepcionMercancia',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('numero', models.CharField(editable=False, max_length=20, verbose_name='Número')),
                ('estado', models.CharField(choices=[('borrador', 'Borrador'), ('confirmada', 'Confirmada'), ('anulada', 'Anulada')], db_index=True, default='borrador', max_length=12, verbose_name='Estado')),
                ('fecha_recepcion', models.DateField(verbose_name='Fecha de recepción')),
                ('numero_factura_proveedor', models.CharField(blank=True, max_length=50, verbose_name='N.º de factura / remisión del proveedor')),
                ('observaciones', models.TextField(blank=True, verbose_name='Observaciones')),
                ('fecha_creacion', models.DateTimeField(auto_now_add=True, verbose_name='Fecha de registro')),
                ('fecha_confirmacion', models.DateTimeField(blank=True, null=True, verbose_name='Fecha de confirmación')),
                ('bodega', models.ForeignKey(blank=True, help_text='Vacío = bodega de la orden o la principal.', null=True, on_delete=django.db.models.deletion.PROTECT, related_name='recepciones', to='inventory.bodega', verbose_name='Bodega de destino')),
                ('compra', models.OneToOneField(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='recepcion_origen', to='purchases.compra', verbose_name='Factura de compra generada')),
                ('confirmado_por', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='recepciones_confirmadas', to=settings.AUTH_USER_MODEL, verbose_name='Confirmada por')),
                ('creado_por', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='recepciones_creadas', to=settings.AUTH_USER_MODEL, verbose_name='Registrada por')),
                ('empresa', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='recepciones_mercancia', to='tenants.empresa', verbose_name='Empresa')),
                ('orden', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='recepciones', to='purchases.ordencompra', verbose_name='Orden de compra')),
                ('proveedor', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='recepciones', to='providers.proveedor', verbose_name='Proveedor')),
            ],
            options={
                'verbose_name': 'Recepción de mercancía',
                'verbose_name_plural': 'Recepciones de mercancía',
                'ordering': ['-fecha_recepcion', '-id'],
            },
        ),
        migrations.AddConstraint(
            model_name='recepcionmercancia',
            constraint=models.UniqueConstraint(fields=('empresa', 'numero'), name='unica_recepcion_numero_por_empresa'),
        ),
        migrations.CreateModel(
            name='ItemRecepcion',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('cantidad_recibida', models.PositiveIntegerField(default=0, verbose_name='Cantidad recibida (física)')),
                ('cantidad_danada', models.PositiveIntegerField(default=0, verbose_name='Dañada')),
                ('cantidad_devuelta', models.PositiveIntegerField(default=0, verbose_name='Devuelta al proveedor')),
                ('cantidad_faltante', models.PositiveIntegerField(default=0, verbose_name='Faltante')),
                ('costo_unitario', models.DecimalField(decimal_places=2, default=0, max_digits=12, verbose_name='Costo unitario')),
                ('precio_venta', models.DecimalField(blank=True, decimal_places=2, help_text='Opcional: si se indica, actualiza el precio de venta del producto en esta empresa al confirmar.', max_digits=12, null=True, verbose_name='Precio de venta')),
                ('observacion', models.CharField(blank=True, max_length=200, verbose_name='Observación')),
                ('item_orden', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='recepciones_items', to='purchases.itemordencompra', verbose_name='Ítem de la orden')),
                ('producto', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='recepciones_items', to='inventory.product', verbose_name='Producto')),
                ('recepcion', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='items', to='purchases.recepcionmercancia', verbose_name='Recepción')),
            ],
            options={
                'verbose_name': 'Ítem de recepción',
                'verbose_name_plural': 'Ítems de recepción',
                'ordering': ['id'],
            },
        ),
        migrations.CreateModel(
            name='EventoCompra',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('accion', models.CharField(max_length=40, verbose_name='Acción')),
                ('detalle', models.CharField(blank=True, max_length=255, verbose_name='Detalle')),
                ('fecha', models.DateTimeField(auto_now_add=True, verbose_name='Fecha')),
                ('orden', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='eventos', to='purchases.ordencompra')),
                ('recepcion', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='eventos', to='purchases.recepcionmercancia')),
                ('usuario', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to=settings.AUTH_USER_MODEL)),
            ],
            options={
                'verbose_name': 'Evento de compra',
                'verbose_name_plural': 'Historial de compras',
                'ordering': ['-fecha', '-id'],
            },
        ),
    ]

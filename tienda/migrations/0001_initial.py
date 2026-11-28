import uuid

import django.core.validators
import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    initial = True

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ('tenants', '0006_empresa_empresa_principal_empresaacceso_activo_and_more'),
        ('inventory', '0011_conteo_fisico'),
        ('sales', '0019_alter_salepayment_metodo_pago_required'),
    ]

    operations = [
        migrations.CreateModel(
            name='TiendaConfig',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('publicada', models.BooleanField(default=False, help_text='Si está apagada, la tienda pública responde "no disponible" aunque el módulo esté activo.', verbose_name='Tienda abierta al público')),
                ('nombre_comercial', models.CharField(blank=True, max_length=150, verbose_name='Nombre comercial')),
                ('eslogan', models.CharField(blank=True, max_length=200, verbose_name='Eslogan')),
                ('descripcion', models.TextField(blank=True, verbose_name='Descripción')),
                ('logo', models.ImageField(blank=True, null=True, upload_to='tienda/logos/', verbose_name='Logotipo')),
                ('banner', models.ImageField(blank=True, null=True, upload_to='tienda/banners/', verbose_name='Banner')),
                ('color_primario', models.CharField(default='#0d6efd', max_length=7, validators=[django.core.validators.RegexValidator('^#[0-9a-fA-F]{6}$', 'Usa un color hexadecimal de 6 dígitos, ej. #0d6efd.')], verbose_name='Color principal')),
                ('color_secundario', models.CharField(default='#212529', max_length=7, validators=[django.core.validators.RegexValidator('^#[0-9a-fA-F]{6}$', 'Usa un color hexadecimal de 6 dígitos, ej. #0d6efd.')], verbose_name='Color secundario')),
                ('email_contacto', models.EmailField(blank=True, max_length=254, verbose_name='Correo de contacto')),
                ('telefono_contacto', models.CharField(blank=True, max_length=30, verbose_name='Teléfono')),
                ('whatsapp_contacto', models.CharField(blank=True, max_length=30, verbose_name='WhatsApp')),
                ('direccion_contacto', models.CharField(blank=True, max_length=200, verbose_name='Dirección')),
                ('permite_recogida', models.BooleanField(default=True, verbose_name='Permitir recoger en tienda')),
                ('permite_envio', models.BooleanField(default=False, verbose_name='Permitir envío a domicilio')),
                ('instrucciones_entrega', models.TextField(blank=True, help_text='Costos, zonas y tiempos de envío o dirección de recogida. Se muestra al cliente.', verbose_name='Instrucciones de entrega')),
                ('instrucciones_pago', models.TextField(blank=True, help_text='Cómo pagar (transferencia, contra entrega, etc.). La tienda no procesa pagos en línea.', verbose_name='Instrucciones de pago')),
                ('mostrar_agotados', models.BooleanField(default=False, help_text='Si está activo, los agotados aparecen marcados como "Agotado" y no se pueden comprar.', verbose_name='Mostrar productos agotados')),
                ('ultimo_numero_pedido', models.PositiveIntegerField(default=0, editable=False)),
                ('fecha_actualizacion', models.DateTimeField(auto_now=True)),
                ('empresa', models.OneToOneField(on_delete=django.db.models.deletion.CASCADE, related_name='tienda_config', to='tenants.empresa', verbose_name='Empresa')),
            ],
            options={
                'verbose_name': 'Configuración de tienda online',
                'verbose_name_plural': 'Configuraciones de tienda online',
            },
        ),
        migrations.CreateModel(
            name='PedidoOnline',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('numero', models.PositiveIntegerField(help_text='Consecutivo por empresa.', verbose_name='Número')),
                ('token', models.UUIDField(default=uuid.uuid4, editable=False, help_text='Identificador no adivinable con el que el cliente consulta su pedido.', unique=True, verbose_name='Código de seguimiento')),
                ('clave_idempotencia', models.CharField(blank=True, editable=False, help_text='Evita pedidos duplicados si el cliente envía dos veces el mismo formulario.', max_length=64, null=True)),
                ('estado', models.CharField(choices=[('pendiente', 'Pendiente'), ('confirmado', 'Confirmado'), ('en_preparacion', 'En preparación'), ('listo', 'Listo para entregar'), ('enviado', 'Enviado'), ('entregado', 'Entregado'), ('cancelado', 'Cancelado')], db_index=True, default='pendiente', max_length=20, verbose_name='Estado')),
                ('tipo_entrega', models.CharField(choices=[('recogida', 'Recoger en tienda'), ('envio', 'Envío a domicilio')], default='recogida', max_length=10, verbose_name='Entrega')),
                ('cliente_nombre', models.CharField(max_length=150, verbose_name='Nombre')),
                ('cliente_documento', models.CharField(blank=True, max_length=30, verbose_name='Documento')),
                ('cliente_telefono', models.CharField(max_length=30, verbose_name='Teléfono')),
                ('cliente_email', models.EmailField(blank=True, max_length=254, verbose_name='Correo')),
                ('direccion_entrega', models.CharField(blank=True, max_length=200, verbose_name='Dirección de entrega')),
                ('ciudad_entrega', models.CharField(blank=True, max_length=100, verbose_name='Ciudad')),
                ('notas_cliente', models.TextField(blank=True, verbose_name='Notas del cliente')),
                ('subtotal', models.DecimalField(decimal_places=2, default=0, max_digits=14, verbose_name='Subtotal')),
                ('total', models.DecimalField(decimal_places=2, default=0, max_digits=14, verbose_name='Total')),
                ('stock_reservado', models.BooleanField(default=False, help_text='True mientras las unidades de este pedido están descontadas del inventario.', verbose_name='Stock reservado')),
                ('fecha_creacion', models.DateTimeField(auto_now_add=True, verbose_name='Fecha')),
                ('fecha_actualizacion', models.DateTimeField(auto_now=True)),
                ('empresa', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='pedidos_online', to='tenants.empresa', verbose_name='Empresa')),
                ('venta', models.OneToOneField(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='pedido_online', to='sales.sale', verbose_name='Venta registrada')),
            ],
            options={
                'verbose_name': 'Pedido online',
                'verbose_name_plural': 'Pedidos online',
                'ordering': ['-fecha_creacion', '-id'],
            },
        ),
        migrations.CreateModel(
            name='PedidoOnlineItem',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('nombre', models.CharField(max_length=150)),
                ('codigo', models.CharField(blank=True, max_length=50)),
                ('cantidad', models.PositiveIntegerField(default=1)),
                ('precio_unitario', models.DecimalField(decimal_places=2, default=0, max_digits=12)),
                ('subtotal', models.DecimalField(decimal_places=2, default=0, max_digits=14)),
                ('pedido', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='items', to='tienda.pedidoonline')),
                ('producto', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='items_pedido_online', to='inventory.product')),
            ],
            options={
                'verbose_name': 'Ítem de pedido online',
                'verbose_name_plural': 'Ítems de pedido online',
                'ordering': ['id'],
            },
        ),
        migrations.CreateModel(
            name='PedidoOnlineEvento',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('estado_anterior', models.CharField(blank=True, max_length=20)),
                ('estado_nuevo', models.CharField(max_length=20)),
                ('nota', models.CharField(blank=True, max_length=255)),
                ('fecha', models.DateTimeField(auto_now_add=True)),
                ('pedido', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='eventos', to='tienda.pedidoonline')),
                ('usuario', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to=settings.AUTH_USER_MODEL)),
            ],
            options={
                'verbose_name': 'Evento de pedido online',
                'verbose_name_plural': 'Eventos de pedido online',
                'ordering': ['fecha', 'id'],
            },
        ),
        migrations.AddConstraint(
            model_name='pedidoonline',
            constraint=models.UniqueConstraint(fields=('empresa', 'numero'), name='tienda_pedido_numero_unico_por_empresa'),
        ),
        migrations.AddConstraint(
            model_name='pedidoonline',
            constraint=models.UniqueConstraint(fields=('empresa', 'clave_idempotencia'), name='tienda_pedido_clave_unica_por_empresa'),
        ),
    ]

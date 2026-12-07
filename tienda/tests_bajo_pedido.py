from datetime import datetime, timedelta, timezone as utc
from unittest.mock import patch

from django.test import Client
from django.urls import reverse
from django.utils import timezone

from cashregister.denominations import DENOMINACIONES
from cashregister.models import CashSession
from company.models import Company
from inventory.models import Product

from . import services
from .models import PedidoOnline
from .resumen import zona_empresa
from .tests import TiendaBase


class ProductoBajoPedidoTests(TiendaBase):
    def test_alta_y_checkout_con_stock_cero(self):
        self.entrar(self.admin_a, self.a)
        alta = reverse('tienda:catalogo_producto_nuevo')
        datos = {
            'nombre': 'Kurta bajo pedido', 'codigo': 'KT-1', 'unidad_medida': 'UND',
            'precio_venta': '85000', 'visible_en_tienda': 'on', 'bajo_pedido': 'on',
        }
        self.assertContains(self.client.post(alta, datos), 'Indica cuántos días')
        self.assertFalse(Product.objects.filter(empresa=self.a, codigo='KT-1').exists())
        self.assertEqual(self.client.post(alta, {**datos, 'dias_entrega': 12}).status_code, 302)
        producto = Product.objects.get(empresa=self.a, codigo='KT-1')
        pe = producto.disponibilidad_en(self.a)
        self.assertEqual(pe.stock, 0)
        self.assertEqual(pe.dias_entrega_bajo_pedido, 12)
        self.assertIn(producto.categoria_id, services.categorias_con_productos(self.a).values_list('pk', flat=True))

        cliente = Client()
        ficha = reverse('tienda_publica:producto', args=[self.a.slug, producto.pk])
        self.assertContains(cliente.get(ficha), 'Entrega en 12 días')
        agregar = reverse('tienda_publica:carrito_agregar', args=[self.a.slug, producto.pk])
        self.assertEqual(cliente.post(agregar, {'cantidad': 2}).status_code, 302)
        carrito = cliente.get(reverse('tienda_publica:carrito', args=[self.a.slug]))
        self.assertContains(carrito, '12 días estimados')
        self.assertEqual(carrito.context['lineas'][0]['cantidad'], 2)
        checkout = reverse('tienda_publica:checkout', args=[self.a.slug])
        self.assertContains(cliente.get(checkout), '12 días estimados')
        compra = cliente.post(checkout, self.datos(clave='bajo-pedido-1'), follow=True)
        self.assertContains(compra, 'Entrega estimada')
        pedido = PedidoOnline.objects.get(empresa=self.a)
        item = pedido.items.get()
        self.assertEqual((item.cantidad, item.dias_entrega_bajo_pedido), (2, 12))
        self.assertEqual(pedido.fecha_entrega_estimada - timezone.localdate(pedido.fecha_creacion, zona_empresa(self.a)), timedelta(days=12))

        editar = reverse('tienda:catalogo_producto_editar', args=[pe.pk])
        self.assertEqual(self.client.post(editar, {**datos, 'dias_entrega': 5}).status_code, 302)
        item.refresh_from_db()
        self.assertEqual(item.dias_entrega_bajo_pedido, 12)
        services.cambiar_estado(pedido.pk, self.a, 'cancelado', self.admin_a)
        self.assertEqual(self.stock(pe), 0)

    def test_edicion_respeta_empresa(self):
        self.entrar(self.admin_a, self.a)
        url = reverse('tienda:catalogo_producto_editar', args=[self.pb_visible.pk])
        self.assertEqual(self.client.get(url).status_code, 404)


class FacturacionBajoPedidoTests(TiendaBase):
    @patch('django.utils.timezone.now', return_value=datetime(2026, 12, 5, 16, tzinfo=utc.utc))
    def test_pedido_mixto_reserva_solo_productos_con_stock(self, ahora):
        company = Company.para_empresa(self.a)
        efectivo = company.metodos_pago.create(nombre='Efectivo', codigo='efectivo', afecta_caja=True)
        CashSession.objects.create(
            empresa=self.a, usuario=self.admin_a, saldo_inicial=0,
            apertura_denominaciones={str(d): 0 for d in DENOMINACIONES},
        )
        hecho = self._producto(self.a, 'Bajo pedido', 'HECHO', stock=0, precio='25000', visible=True)
        hecho.dias_entrega_bajo_pedido = 7
        hecho.save(update_fields=['dias_entrega_bajo_pedido'])
        pedido, _ = services.crear_pedido(
            self.a, {hecho.producto_id: 2, self.pa_visible.producto_id: 1}, self.datos(),
        )
        self.assertEqual(self.stock(hecho), 0)
        self.assertEqual(self.stock(self.pa_visible), 2)
        for estado in ('confirmado', 'en_preparacion', 'listo', 'entregado'):
            services.cambiar_estado(pedido.pk, self.a, estado, self.admin_a)
        venta = services.facturar_pedido(pedido.pk, self.a, self.admin_a, efectivo.pk)
        self.assertFalse(venta.items.get(producto=hecho.producto).movio_inventario)
        self.assertTrue(venta.items.get(producto=self.pa_visible.producto).movio_inventario)
        self.assertEqual(self.stock(hecho), 0)
        self.assertEqual(self.stock(self.pa_visible), 2)

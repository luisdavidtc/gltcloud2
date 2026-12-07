from datetime import timedelta
from decimal import Decimal

from django.test import Client as Navegador
from django.urls import reverse
from django.utils import timezone

from clients.models import Client
from sales.models import NotaVenta, Sale

from .analitica_models import CarritoMedido, VisitaTienda
from .models import PedidoOnline
from .tests import TiendaBase


class AnaliticaTiendaTests(TiendaBase):
    def test_medicion_conectada_al_carrito_orden_y_factura(self):
        publico = Navegador()
        argumentos = [self.a.slug]
        portada = reverse('tienda_publica:catalogo', args=argumentos)
        for _ in range(2):
            self.assertEqual(publico.get(portada).status_code, 200)
        self.assertEqual(VisitaTienda.objects.filter(empresa=self.a).count(), 1)

        agregar = reverse('tienda_publica:carrito_agregar', args=[*argumentos, self.pa_visible.producto_id])
        self.assertEqual(publico.post(agregar, {'cantidad': 1}).status_code, 302)
        carrito = CarritoMedido.objects.get(empresa=self.a)
        CarritoMedido.objects.filter(pk=carrito.pk).update(actualizado=timezone.now() - timedelta(hours=2))

        self.entrar(self.admin_a, self.a)
        resumen = reverse('tienda:resumen')
        pendiente = self.client.get(resumen, {'dias': '7'})
        self.assertEqual(pendiente.status_code, 200)
        self.assertEqual(pendiente.context['carritos_abandonados'], 1)
        self.assertEqual(pendiente.context['importe_abandonado'], Decimal('100000'))

        url = reverse('tienda_publica:checkout', args=argumentos)
        self.assertEqual(publico.post(url, self.datos(clave='analitica-carrito')).status_code, 302)
        pedido = PedidoOnline.objects.get(empresa=self.a)
        carrito.refresh_from_db()
        self.assertEqual(carrito.pedido_id, pedido.pk)
        cliente = Client.objects.create(empresa=self.a, nombre='Cliente analítica', documento='111')
        venta = Sale.objects.create(
            empresa=self.a, cliente=cliente, vendedor=self.admin_a, estado=Sale.Estado.PENDIENTE,
            total=pedido.total,
        )
        Sale.objects.filter(pk=venta.pk).update(estado=Sale.Estado.COMPLETADA)
        PedidoOnline.objects.filter(pk=pedido.pk).update(venta=venta)
        comprado = self.client.get(resumen, {'dias': '7'})
        self.assertEqual(comprado.context['carritos_abandonados'], 0)
        self.assertEqual(comprado.context['compradores'], 1)
        self.assertEqual(comprado.context['conversion'], 100)
        self.assertEqual(comprado.context['ticket_promedio'], Decimal('100000'))

        NotaVenta.objects.create(
            empresa=self.a, venta=venta, consecutivo=1, tipo=NotaVenta.Tipo.CREDITO,
            motivo=NotaVenta.Motivo.DEVOLUCION, valor=pedido.total,
        )
        reembolso = self.client.get(resumen, {'dias': '7'})
        self.assertEqual(reembolso.context['pedidos_facturados'], 0)
        self.assertEqual(reembolso.context['conversion'], 0)

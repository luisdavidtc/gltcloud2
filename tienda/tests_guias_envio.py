from unittest.mock import patch

from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse

from . import services
from .models import GuiaEnvio, PedidoOnline
from .tests import TiendaBase


class GuiaEnvioTests(TiendaBase):
    def setUp(self):
        super().setUp()
        self.entrar(self.admin_a, self.a)
        self.pedido, _ = services.crear_pedido(
            self.a, {self.pa_visible.producto_id: 1}, self.datos(),
        )

    def test_extraccion_solo_propone_y_guardar_genera_historial(self):
        url = reverse('tienda:guia_nueva', args=[self.pedido.pk])
        contenido = b'%PDF-1.4 prueba'
        with patch('tienda.guias_views.extraer_guia', return_value={'numero': '0045'}):
            respuesta = self.client.post(url, {'accion': 'leer', 'archivo': SimpleUploadedFile('guia.pdf', contenido)})
        self.assertEqual(respuesta.json()['campos']['numero'], '0045')
        self.assertFalse(GuiaEnvio.objects.exists())

        respuesta = self.client.post(url, {
            'numero': '0046', 'cobro': 'contraentrega', 'monto_recaudo': '100000',
            'archivo': SimpleUploadedFile('guia.pdf', contenido),
        })
        self.assertEqual(respuesta.status_code, 302)
        guia = self.pedido.guias_envio.get()
        self.assertEqual(guia.datos['numero'], '0046')
        self.assertEqual(guia.contenido_archivo, contenido)
        self.assertTrue(self.pedido.eventos.filter(usuario=self.admin_a, nota__contains='0046').exists())
        imprimir = reverse('tienda:guia_imprimir', args=[self.pedido.pk])
        self.assertContains(self.client.get(imprimir), 'CONTRAENTREGA')
        self.assertContains(self.client.get(imprimir), self.pa_visible.producto.codigo)
        PedidoOnline.objects.filter(pk=self.pedido.pk).update(estado_pago='aprobado')
        self.assertContains(self.client.get(imprimir), 'Pagado · No recaudar')
        self.entrar(self.admin_b, self.b)
        self.assertEqual(self.client.get(imprimir).status_code, 404)

    def test_entregado_desde_preparacion_con_historial(self):
        for estado in ('confirmado', 'en_preparacion'):
            services.cambiar_estado(self.pedido.pk, self.a, estado, self.admin_a)
        detalle = reverse('tienda:pedido_detalle', args=[self.pedido.pk])
        self.assertContains(self.client.get(detalle), 'value="entregado"')
        url = reverse('tienda:pedido_estado', args=[self.pedido.pk])
        self.assertEqual(self.client.post(url, {'estado': 'entregado'}).status_code, 302)
        self.pedido.refresh_from_db()
        self.assertEqual(self.pedido.estado, PedidoOnline.Estado.ENTREGADO)
        self.assertFalse(self.pedido.venta_id)
        self.assertTrue(self.pedido.eventos.filter(estado_nuevo='entregado', usuario=self.admin_a).exists())
        self.assertContains(self.client.get(detalle), 'Venta')

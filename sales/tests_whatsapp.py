"""WhatsApp: API oficial (simulada), estados, reintentos y respaldo manual.

Ejecutar con: python manage.py test sales.tests_whatsapp
"""

import io
import json
import urllib.error
from unittest import mock

from django.test import override_settings
from django.urls import reverse

from inventory.tests_kardex import BaseKardex
from sales import whatsapp
from sales.models import EnvioVenta

CONFIG = dict(WHATSAPP_CLOUD_TOKEN='tok', WHATSAPP_CLOUD_PHONE_ID='123', WHATSAPP_CLOUD_API_VERSION='v21.0')


class _Resp:
    def __init__(self, datos):
        self._d = json.dumps(datos).encode()

    def read(self):
        return self._d

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class WhatsAppTests(BaseKardex):

    def setUp(self):
        super().setUp()
        self.venta = self.vender(1)
        self.cliente.celular = '3001234567'
        self.cliente.save()
        self.url = reverse('sales:sale_whatsapp', args=[self.venta.pk])

    @override_settings(WHATSAPP_CLOUD_TOKEN='', WHATSAPP_CLOUD_PHONE_ID='')
    def test_sin_integracion_usa_enlace_manual(self):
        self.assertFalse(whatsapp.disponible())
        r = self.client.post(self.url)
        self.assertTrue(r['Location'].startswith('https://wa.me/573001234567'))
        self.assertEqual(EnvioVenta.objects.get().estado, 'compartido')

    @override_settings(**CONFIG)
    def test_envio_automatico_exitoso_arma_la_peticion_correcta(self):
        with mock.patch('urllib.request.urlopen', return_value=_Resp({'messages': [{'id': 'wamid.1'}]})) as u:
            r = self.client.post(self.url)
        self.assertEqual(r['Location'], reverse('sales:sale_detail', args=[self.venta.pk]))       # no redirige a wa.me
        req = u.call_args[0][0]
        self.assertEqual(req.full_url, 'https://graph.facebook.com/v21.0/123/messages')
        self.assertEqual(req.get_header('Authorization'), 'Bearer tok')
        cuerpo = json.loads(req.data)
        self.assertEqual((cuerpo['to'], cuerpo['type'], cuerpo['messaging_product']), ('573001234567', 'text', 'whatsapp'))
        self.assertIn('Ana', cuerpo['text']['body'])
        e = EnvioVenta.objects.get()
        self.assertEqual((e.estado, e.intentos, e.error), ('enviado', 1, ''))

    @override_settings(**CONFIG)
    def test_rechazo_del_proveedor_queda_fallido_y_se_reintenta(self):
        err = urllib.error.HTTPError('u', 400, 'bad', {}, io.BytesIO(json.dumps({'error': {'message': 'Fuera de la ventana de 24 h'}}).encode()))
        with mock.patch('urllib.request.urlopen', side_effect=err):
            self.client.post(self.url)
        e = EnvioVenta.objects.get()
        self.assertEqual(e.estado, 'fallido')
        self.assertIn('24 h', e.error)
        reintento = reverse('sales:envio_reintentar', args=[self.venta.pk, e.pk])
        with mock.patch('urllib.request.urlopen', return_value=_Resp({'messages': [{'id': 'wamid.2'}]})):
            self.client.post(reintento)
        e.refresh_from_db()
        self.assertEqual((e.estado, e.intentos, EnvioVenta.objects.count()), ('enviado', 2, 1))
        with mock.patch('urllib.request.urlopen') as u:
            self.client.post(reintento)                                                           # ya enviado: no reenvía
        u.assert_not_called()

    @override_settings(**CONFIG)
    def test_sin_red_no_rompe_la_venta(self):
        with mock.patch('urllib.request.urlopen', side_effect=urllib.error.URLError('sin red')):
            r = self.client.post(self.url)
        self.assertEqual(r.status_code, 302)
        self.assertEqual(EnvioVenta.objects.get().estado, 'fallido')
        self.venta.refresh_from_db()
        self.assertEqual(self.venta.estado, 'completada')

    @override_settings(**CONFIG)
    def test_respuesta_sin_id_se_considera_fallo(self):
        with mock.patch('urllib.request.urlopen', return_value=_Resp({})):
            self.client.post(self.url)
        self.assertEqual(EnvioVenta.objects.get().estado, 'fallido')

    @override_settings(WHATSAPP_CLOUD_TOKEN='', WHATSAPP_CLOUD_PHONE_ID='')
    def test_reintento_de_whatsapp_sin_integracion_avisa(self):
        e = EnvioVenta.objects.create(empresa=self.matriz, venta=self.venta, canal='whatsapp', destinatario='573001234567', estado='fallido')
        r = self.client.post(reverse('sales:envio_reintentar', args=[self.venta.pk, e.pk]), follow=True)
        self.assertContains(r, 'no está configurada')
        e.refresh_from_db()
        self.assertEqual(e.estado, 'fallido')

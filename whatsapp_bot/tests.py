import hashlib
import hmac
import json
import time
from types import SimpleNamespace
from unittest.mock import patch

from django.test import SimpleTestCase, override_settings
from django.urls import reverse

from .conversacion import estado_orden, menu, responder


class WebhookTests(SimpleTestCase):
    @patch.dict('os.environ', {'WHATSAPP_BOT_META_APP_SECRET': 'secreto', 'WHATSAPP_BOT_VERIFY_TOKEN': 'verificador'})
    def test_verifica_meta_y_rechaza_post_sin_firma(self):
        url = reverse('whatsapp_bot_webhook')
        respuesta = self.client.get(url, {
            'hub.mode': 'subscribe', 'hub.verify_token': 'verificador', 'hub.challenge': '123',
        })
        self.assertEqual((respuesta.status_code, respuesta.content), (200, b'123'))
        self.assertEqual(self.client.post(url, {}, content_type='application/json').status_code, 403)

    @override_settings(WHATSAPP_CLOUD_PHONE_ID='123', WHATSAPP_CLOUD_TOKEN='token')
    @patch.dict('os.environ', {
        'WHATSAPP_BOT_META_APP_SECRET': 'secreto', 'WHATSAPP_BOT_VERIFY_TOKEN': 'verificador',
        'WHATSAPP_BOT_EMPRESA_ID': '1',
    })
    def test_evento_firmado_mismo_numero_y_reintento(self):
        mensaje = {'id': 'wamid.1', 'from': '573001234567', 'timestamp': str(int(time.time())),
                   'type': 'text', 'text': {'body': 'menu'}}
        valor = {'metadata': {'phone_number_id': '123'}, 'messages': [mensaje]}
        evento = {'object': 'whatsapp_business_account',
                  'entry': [{'changes': [{'field': 'messages', 'value': valor}]}]}

        def entregar():
            cuerpo = json.dumps(evento).encode()
            firma = 'sha256=' + hmac.new(b'secreto', cuerpo, hashlib.sha256).hexdigest()
            return self.client.post(reverse('whatsapp_bot_webhook'), cuerpo, content_type='application/json',
                                    HTTP_X_HUB_SIGNATURE_256=firma)

        empresa = SimpleNamespace(pk=1, esta_activa=True)
        with patch('whatsapp_bot.views.Empresa.objects.filter') as empresas, patch(
            'whatsapp_bot.views.redis', side_effect=['OK', 'OK', None, 1, 1, 'OK', None, 'done', 1],
        ), patch('whatsapp_bot.views.responder', return_value=(menu(True), {})), patch(
            'whatsapp_bot.views.enviar',
        ) as enviar:
            empresas.return_value.first.return_value = empresa
            self.assertEqual(entregar().status_code, 200)
            self.assertEqual(entregar().status_code, 200)
            valor['metadata']['phone_number_id'] = '999'
            self.assertEqual(entregar().status_code, 200)
            enviar.assert_called_once_with('573001234567', menu(True))


class ConversacionTests(SimpleTestCase):
    @patch('whatsapp_bot.conversacion.empresa_tiene_modulo', return_value=True)
    @patch('whatsapp_bot.conversacion.clasificar', return_value={
        'intencion': 'reparacion', 'modelo': 'iPhone 15 Pro Max', 'servicio': 'pantalla',
    })
    @patch.dict('os.environ', {'WHATSAPP_BOT_REPAIR_CATALOG': '{"iphone 15 pro max|pantalla":{"GX OLED":"GX-15"}}'})
    def test_cotizacion_usa_precio_del_erp(self, clasificar, modulo):
        fila = SimpleNamespace(producto=SimpleNamespace(codigo='GX-15'), precio_venta=650000, stock=2)
        with patch('whatsapp_bot.conversacion.ProductoEmpresa.objects.select_related') as productos:
            productos.return_value.filter.return_value = [fila]
            respuesta, contexto = responder(SimpleNamespace(moneda='COP'), '573001234567',
                                            'Se dañó el display del 15 Pro Max', None, {})
        self.assertIn('GX OLED: 650.000 COP', respuesta)
        self.assertEqual(contexto['servicio'], 'pantalla')

    def test_estado_privado_y_menu_segun_modulo(self):
        orden = SimpleNamespace(
            numero_orden='OS-00001', get_estado_display=lambda: 'Reparado',
            cliente=SimpleNamespace(telefono='3001234567', celular=''),
        )
        with patch('whatsapp_bot.conversacion.RepairOrder.objects.filter') as ordenes:
            ordenes.return_value.select_related.return_value.first.return_value = orden
            self.assertIn('Reparado', estado_orden(1, '573001234567', 'OS-00001'))
            self.assertNotIn('Reparado', estado_orden(1, '573001234568', 'OS-00001'))
        self.assertNotIn('reparacion', [fila['id'] for fila in menu(False)['action']['sections'][0]['rows']])

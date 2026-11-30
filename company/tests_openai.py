from unittest.mock import patch
from urllib.error import HTTPError

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from platform_admin.models import EmpresaModulo, Modulo
from tenants.models import Empresa

from .models import ConfiguracionIA
from .openai_config import credencial_openai


class IntegracionOpenAITests(TestCase):
    def setUp(self):
        entorno = patch.dict('os.environ', {
            'SECRET_KEY': 'secreto-de-prueba-configuracion-openai',
            'OPENAI_SETTINGS_ENCRYPTION_KEY': '',
            'OPENAI_API_KEY': 'sk-prueba-entorno-0000',
        })
        entorno.start()
        self.addCleanup(entorno.stop)
        self.empresa = Empresa.objects.create(nombre_comercial='Prueba IA', nit='980881', estado='activa')
        self.admin = get_user_model().objects.create_user(username='admin-ia', empresa=self.empresa, role='admin')
        self.client.force_login(self.admin)
        modulo, _ = Modulo.objects.get_or_create(codigo='compras', defaults={'nombre': 'Compras'})
        EmpresaModulo.objects.update_or_create(empresa=self.empresa, modulo=modulo, defaults={'activo': True})
        self.pantalla = reverse('company:inteligencia_artificial')
        self.llave = 'sk-proj-credencial-prueba-9876'

    def test_guardar_enmascarar_probar_y_eliminar(self):
        previa = self.client.get(self.pantalla)
        self.assertContains(previa, '…0000')
        self.assertNotContains(previa, 'sk-prueba-entorno-0000')
        self.client.post(self.pantalla, {'accion': 'guardar', 'openai_api_key': self.llave})
        config = ConfiguracionIA.objects.get(empresa=self.empresa)
        self.assertNotIn(self.llave, config.openai_api_key)
        self.assertEqual(credencial_openai(config).llave, self.llave)
        otra = Empresa.objects.create(nombre_comercial='Otra IA', nit='980883', estado='activa')
        self.assertEqual(credencial_openai(ConfiguracionIA(empresa=otra)).llave, 'sk-prueba-entorno-0000')
        respuesta = self.client.get(self.pantalla)
        self.assertContains(respuesta, '…9876')
        self.assertNotContains(respuesta, self.llave)

        with patch('company.views_ia.urlopen') as openai:
            respuesta = self.client.post(self.pantalla, {'accion': 'probar'}, follow=True)
            self.assertEqual(openai.call_args.args[0].get_header('Authorization'), f'Bearer {self.llave}')
        self.assertContains(respuesta, 'Conexión exitosa')
        self.assertContains(respuesta, 'Conectada')
        error = HTTPError('https://api.openai.com', 401, '', None, None)
        with patch('company.views_ia.urlopen', side_effect=error):
            respuesta = self.client.post(self.pantalla, {'accion': 'probar'}, follow=True)
        self.assertContains(respuesta, 'Llave inválida')
        self.client.post(self.pantalla, {'accion': 'eliminar'})
        config.refresh_from_db()
        self.assertEqual(config.openai_api_key, '')
        self.assertEqual(credencial_openai(config).llave, 'sk-prueba-entorno-0000')

    def test_switch_desactiva_boton_y_endpoint_y_configuracion_requiere_admin(self):
        url_compra = reverse('purchases:purchase_create')
        self.assertContains(self.client.get(url_compra), 'id="facturaOCRSubir"')
        self.client.post(self.pantalla, {'accion': 'escaneo'})
        self.assertNotContains(self.client.get(url_compra), 'id="facturaOCRSubir"')
        self.assertEqual(self.client.post(reverse('scan_factura')).status_code, 403)
        vendedor = get_user_model().objects.create_user(username='vendedor-ia', empresa=self.empresa, role='vendedor')
        self.client.force_login(vendedor)
        self.assertEqual(self.client.get(self.pantalla).status_code, 403)
        self.assertEqual(self.client.post(self.pantalla, {'accion': 'escaneo', 'escaneo_activo': '1'}).status_code, 403)
        self.assertFalse(ConfiguracionIA.objects.get(empresa=self.empresa).escaneo_activo)

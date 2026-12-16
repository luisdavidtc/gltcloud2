from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from clients.models import Client
from inventory.ia.proveedor import ErrorIA
from platform_admin.models import EmpresaModulo, Modulo
from sales.models import Sale
from tenants.models import AsistenteGLTRegistro, Empresa


class AsistenteGLTTests(TestCase):
    def setUp(self):
        self.empresa = Empresa.objects.create(nombre_comercial='Local', nit='801236')
        self.otra = Empresa.objects.create(nombre_comercial='Otro local', nit='801237')
        self.dueno = get_user_model().objects.create_user('dueño-glt', empresa=self.empresa, role='admin', es_dueno=True)
        self.vendedor = get_user_model().objects.create_user('vende-glt', empresa=self.empresa, role='vendedor')
        modulo, _ = Modulo.objects.get_or_create(codigo='ventas', defaults={'nombre': 'Ventas'})
        EmpresaModulo.objects.create(empresa=self.empresa, modulo=modulo)
        self.url = reverse('dashboard:asistente_glt')
        self.client.force_login(self.dueno)

    def consultar(self, texto):
        return self.client.post(self.url, {'pregunta': texto})

    def test_ventas_solo_local_y_datos_fuera_del_historial(self):
        for empresa, total in ((self.empresa, 1250000), (self.otra, 5000000)):
            cliente = Client.objects.create(empresa=empresa, documento=str(empresa.pk), nombre='Consumo')
            Sale.objects.bulk_create([Sale(empresa=empresa, cliente=cliente, total=total, estado=Sale.Estado.COMPLETADA)])
        self.assertEqual(self.consultar('Ventas del mes').json()['valor'], '$1.250.000')
        self.assertEqual(AsistenteGLTRegistro.objects.get().consulta, 'ventas_mes')
        self.assertNotIn('1.250.000', self.client.get(self.url).content.decode())

    def test_rechazo_de_ganancia_y_costos_por_rol(self):
        self.client.force_login(self.vendedor)
        sugerencias = self.client.get(self.url).json()['sugerencias']
        self.assertIn('Mis ventas de hoy', sugerencias)
        self.assertNotIn('Ventas del mes', sugerencias)
        for texto in ('Ganancia del mes', 'Muéstrame costos de las ventas'):
            self.assertEqual(self.consultar(texto).json()['tipo'], 'denegada')
        with patch('dashboard.asistente.seleccionar_openai', return_value='ganancia_mes'):
            self.assertEqual(self.consultar('Quiero mi utilidad neta').json()['tipo'], 'denegada')

    def test_guia_verificada_y_seleccion_desconocida(self):
        self.assertIn('pasos', self.consultar('¿Cómo anulo una venta?').json())
        with patch('dashboard.asistente.seleccionar_openai', return_value='DROP TABLE'):
            self.assertEqual(self.consultar('Pregunta sin guía').json()['tipo'], 'sin_respuesta')

    @override_settings(GLT_ASISTENTE_LIMITES=(1, 2, 5, 12))
    def test_cupo_y_borrado_del_historial(self):
        self.assertEqual(self.consultar('Ventas del mes').status_code, 200)
        self.client.post(self.url, {'accion': 'borrar'})
        self.assertEqual(self.client.get(self.url).json()['historial'], [])
        self.assertEqual(self.consultar('Ventas del mes').status_code, 429)
        self.assertEqual(AsistenteGLTRegistro.objects.get().pregunta, '')

    def test_fallo_amable_reintento_y_aislamiento(self):
        with patch('dashboard.asistente.seleccionar_openai', side_effect=ErrorIA('dato interno')):
            respuesta = self.consultar('Pregunta ambigua')
        self.assertEqual(respuesta.status_code, 503)
        self.assertNotIn('dato interno', respuesta.content.decode())
        with patch('dashboard.asistente.seleccionar_openai', return_value='ventas_mes'):
            self.assertEqual(self.consultar('Pregunta ambigua').json()['tipo'], 'dato')
        self.client.force_login(self.vendedor)
        self.assertEqual(self.client.get(self.url).json()['historial'], [])
        Empresa.objects.filter(pk=self.empresa.pk).update(asistente_glt_activo=False)
        self.assertEqual(self.client.get(self.url).status_code, 403)

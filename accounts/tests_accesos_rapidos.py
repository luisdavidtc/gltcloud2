from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from platform_admin.models import EmpresaModulo, Modulo
from tenants.models import Empresa


class AccesosRapidosTests(TestCase):
    def setUp(self):
        empresa = Empresa.objects.create(nombre_comercial='Tienda de prueba', nit='999851', estado='activa')
        usuarios = get_user_model().objects
        self.admin = usuarios.create_user(username='admin-accesos', empresa=empresa, role='admin', es_dueno=True)
        self.vendedor = usuarios.create_user(username='vendedor-accesos', empresa=empresa, role='vendedor')
        for codigo in ('ventas', 'compras', 'reparaciones', 'reportes', 'inventario'):
            modulo, _ = Modulo.objects.get_or_create(codigo=codigo, defaults={'nombre': codigo})
            EmpresaModulo.objects.update_or_create(empresa=empresa, modulo=modulo, defaults={'activo': True})
        self.url = reverse('accounts:accesos_rapidos')

    def test_predeterminados_y_guardado_en_orden_por_usuario(self):
        self.client.force_login(self.admin)
        respuesta = self.client.get(self.url)
        self.assertContains(respuesta, 'botonAccesosRapidos')
        self.assertEqual([acceso['codigo'] for acceso in respuesta.context['accesos_rapidos']],
                         ['pos', 'compras', 'reparaciones', 'reportes'])
        self.assertRedirects(self.client.post(self.url, {'acceso': ['inventario', 'pos'], 'volver': self.url}),
                             self.url, fetch_redirect_response=False)
        respuesta = self.client.get(self.url)
        self.assertEqual([acceso['codigo'] for acceso in respuesta.context['accesos_rapidos']], ['inventario', 'pos'])
        self.vendedor.refresh_from_db()
        self.assertIsNone(self.vendedor.accesos_rapidos)
        self.client.post(self.url, {'volver': self.url})
        self.admin.refresh_from_db()
        self.assertEqual(self.admin.accesos_rapidos, [])
        self.assertEqual(self.client.get(self.url).context['accesos_rapidos'], [])

    def test_filtra_y_rechaza_codigo_sin_permiso_o_inactivo(self):
        self.client.force_login(self.vendedor)
        respuesta = self.client.get(self.url)
        opciones = {acceso['codigo'] for acceso in respuesta.context['opciones']}
        self.assertIn('pos', opciones)
        self.assertNotIn('reportes', opciones)
        self.assertNotIn('tienda_online', opciones)
        for codigo in ('reportes', 'tienda_online', 'https://example.com'):
            self.assertContains(self.client.post(self.url, {'acceso': ['pos', codigo]}), 'Revisa la selección')
        self.vendedor.refresh_from_db()
        self.assertIsNone(self.vendedor.accesos_rapidos)

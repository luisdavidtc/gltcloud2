from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from tenants.models import Empresa


class DashboardUtilidadTests(TestCase):
    def test_solo_dueno_recibe_ganancia_y_serie_de_utilidad(self):
        empresa = Empresa.objects.create(nombre_comercial='Dashboard', nit='DASH-PRUEBA')
        usuario = get_user_model().objects.create_user(
            username='dashboard-admin', empresa=empresa, role='admin', es_dueno=True,
        )
        self.client.force_login(usuario)
        url = reverse('dashboard:index')
        respuesta = self.client.get(url)
        self.assertContains(respuesta, 'Ganancia del mes')
        self.assertIn('utilidad', respuesta.context['grafico'])

        for rol in ('admin', 'vendedor'):
            with self.subTest(rol=rol):
                usuario.role = rol
                usuario.es_dueno = False
                usuario.save(update_fields=['role', 'es_dueno'])
                respuesta = self.client.get(url)
                self.assertContains(respuesta, 'Ventas del día')
                self.assertNotContains(respuesta, 'Ganancia del mes')
                self.assertNotIn('utilidad', respuesta.context['grafico'])

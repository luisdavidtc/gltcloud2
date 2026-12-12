from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from core.modulos import DEPENDENCIAS_GASTRONOMIA
from platform_admin.models import EmpresaModulo, Modulo, RegistroAuditoria
from tenants.models import Empresa

from .models import ConfiguracionGastronomica


class FaseUnoTests(TestCase):
    def setUp(self):
        self.empresa = Empresa.objects.create(nombre_comercial='Sucursal A', nit='901-1', estado='activa')
        self.otra = Empresa.objects.create(nombre_comercial='Sucursal B', nit='901-2', estado='activa')
        self.user = get_user_model().objects.create_user(username='admin-a', password='prueba', role='admin',
                                                         empresa=self.empresa)
        self.client.force_login(self.user)
        self.panel = reverse('gastronomia:panel')
        self.config = reverse('gastronomia:configuracion')
        self.modulo = Modulo.objects.get(codigo='gastronomia')

    def activar(self, *, dependencias=True):
        EmpresaModulo.objects.create(empresa=self.empresa, modulo=self.modulo)
        if dependencias:
            for codigo in DEPENDENCIAS_GASTRONOMIA:
                m, _ = Modulo.objects.get_or_create(codigo=codigo, defaults={'nombre': codigo})
                EmpresaModulo.objects.create(empresa=self.empresa, modulo=m)

    def test_ninguna_empresa_se_activa_al_migrar(self):
        self.assertFalse(self.modulo.empresas.exists())
        self.assertEqual(self.client.get(self.panel).status_code, 403)
        self.assertEqual(self.client.post(self.config, {'modalidades': ['mesa']}).status_code, 403)

    def test_bloquea_si_falta_dependencia_y_si_se_desactiva_el_modulo(self):
        self.activar(dependencias=False)
        self.assertEqual(self.client.get(self.panel).status_code, 403)
        for codigo in DEPENDENCIAS_GASTRONOMIA:
            m, _ = Modulo.objects.get_or_create(codigo=codigo, defaults={'nombre': codigo})
            EmpresaModulo.objects.create(empresa=self.empresa, modulo=m)
        self.assertEqual(self.client.post(self.config, {'modalidades': ['llevar']}).status_code, 302)
        self.modulo.empresas.filter(empresa=self.empresa).update(activo=False)
        self.assertEqual(self.client.get(self.panel).status_code, 403)
        self.assertTrue(ConfiguracionGastronomica.objects.filter(empresa=self.empresa).exists())

    def test_configuracion_auditada_aislada_y_modalidades_validas(self):
        self.activar()
        self.assertContains(self.client.get(self.panel), 'aún no tiene modalidades')
        self.assertFalse(ConfiguracionGastronomica.objects.exists())
        invalida = self.client.post(self.config, {'modalidades': ['invalida']})
        self.assertContains(invalida, 'opción válida')
        self.assertFalse(ConfiguracionGastronomica.objects.exists())
        respuesta = self.client.post(self.config, {'modalidades': ['mesa', 'ambulante'], 'empresa': self.otra.pk})
        self.assertRedirects(respuesta, self.panel)
        self.assertEqual(ConfiguracionGastronomica.objects.get(empresa=self.empresa).modalidades, ['mesa', 'ambulante'])
        self.assertFalse(ConfiguracionGastronomica.objects.filter(empresa=self.otra).exists())
        self.assertTrue(RegistroAuditoria.objects.filter(empresa=self.empresa, usuario=self.user,
                                                         modelo='gastronomia.ConfiguracionGastronomica').exists())
        self.assertContains(self.client.get(self.panel), 'Venta ambulante')

    def test_cajero_no_puede_configurar(self):
        self.activar()
        cajero = get_user_model().objects.create_user(username='cajero-a', password='prueba', role='cajero',
                                                       empresa=self.empresa)
        self.client.force_login(cajero)
        self.assertEqual(self.client.get(self.panel).status_code, 200)
        respuesta = self.client.post(self.config, {'modalidades': ['mesa']})
        self.assertRedirects(respuesta, reverse('dashboard:index'), fetch_redirect_response=False)
        self.assertFalse(ConfiguracionGastronomica.objects.exists())

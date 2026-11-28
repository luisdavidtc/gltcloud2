"""
Pruebas de la Fase 1 de sucursales: Configuración → Sucursales, entrada
del dueño (admin de la matriz) a sus sucursales y banner de retorno.
"""

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from tenants.models import Empresa, EmpresaAcceso

CustomUser = get_user_model()


class SucursalesFase1Tests(TestCase):

    def setUp(self):
        self.matriz = Empresa.objects.create(nombre_comercial='Matriz', nit='900100100-1', es_principal=True)
        self.bogota = Empresa.objects.create(nombre_comercial='Bogota', nit='900100100-2', empresa_principal=self.matriz)
        self.cali = Empresa.objects.create(nombre_comercial='Cali', nit='900100100-3', empresa_principal=self.matriz)
        self.ajena = Empresa.objects.create(nombre_comercial='Ajena', nit='900200200-1')
        self.sucursal_ajena = Empresa.objects.create(
            nombre_comercial='SucAjena', nit='900200200-2', empresa_principal=self.ajena,
        )

        self.dueno = CustomUser.objects.create_user(
            username='dueno', password='x', role='admin', empresa=self.matriz, email='d@m.com',
        )
        self.vendedor = CustomUser.objects.create_user(
            username='vend', password='x', role='vendedor', empresa=self.matriz, email='v@m.com',
        )
        self.admin_sucursal = CustomUser.objects.create_user(
            username='adminb', password='x', role='admin', empresa=self.bogota, email='a@b.com',
        )

    def _entrar(self, usuario, empresa):
        self.client.force_login(usuario)
        s = self.client.session
        s['empresa_activa_id'] = empresa.pk
        s.save()

    # --- acceso a la pantalla ---
    def test_dueno_ve_sus_sucursales_y_no_las_ajenas(self):
        self._entrar(self.dueno, self.matriz)
        resp = self.client.get(reverse('company:sucursales'))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'Bogota')
        self.assertContains(resp, 'Cali')
        self.assertNotContains(resp, 'SucAjena')

    def test_vendedor_no_puede_ver_sucursales(self):
        self._entrar(self.vendedor, self.matriz)
        resp = self.client.get(reverse('company:sucursales'))
        self.assertIn(resp.status_code, (302, 403))

    def test_admin_de_sucursal_no_ve_hermanas(self):
        self._entrar(self.admin_sucursal, self.bogota)
        resp = self.client.get(reverse('company:sucursales'))
        self.assertEqual(resp.status_code, 200)
        self.assertNotContains(resp, 'Cali')

    # --- entrar / salir ---
    def test_dueno_entra_a_sucursal_sin_empresa_acceso(self):
        self.assertFalse(EmpresaAcceso.objects.exists())
        self._entrar(self.dueno, self.matriz)
        resp = self.client.post(
            reverse('tenants:cambiar_empresa_activa'),
            {'empresa_id': self.bogota.pk, 'next': reverse('dashboard:index')},
        )
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(self.client.session['empresa_activa_id'], self.bogota.pk)
        # El middleware lo sigue aceptando en la siguiente petición.
        self.client.get(reverse('dashboard:index'))
        self.assertEqual(self.client.session['empresa_activa_id'], self.bogota.pk)

    def test_dueno_no_entra_a_empresa_de_otro_grupo(self):
        self._entrar(self.dueno, self.matriz)
        for destino in (self.ajena, self.sucursal_ajena):
            resp = self.client.post(reverse('tenants:cambiar_empresa_activa'), {'empresa_id': destino.pk})
            self.assertEqual(resp.status_code, 403)
        self.assertEqual(self.client.session['empresa_activa_id'], self.matriz.pk)

    def test_vendedor_no_entra_a_sucursal(self):
        self._entrar(self.vendedor, self.matriz)
        resp = self.client.post(reverse('tenants:cambiar_empresa_activa'), {'empresa_id': self.bogota.pk})
        self.assertEqual(resp.status_code, 403)

    def test_sesion_forzada_a_empresa_ajena_cae_a_la_principal(self):
        self._entrar(self.dueno, self.ajena)
        self.client.get(reverse('dashboard:index'))
        self.assertEqual(self.client.session['empresa_activa_id'], self.matriz.pk)

    def test_next_externo_se_ignora(self):
        self._entrar(self.dueno, self.matriz)
        resp = self.client.post(
            reverse('tenants:cambiar_empresa_activa'),
            {'empresa_id': self.bogota.pk, 'next': 'https://evil.example.com/'},
        )
        self.assertEqual(resp.status_code, 302)
        self.assertNotIn('evil.example.com', resp.url)

    def test_rol_del_dueno_en_sucursal_es_admin(self):
        self.assertEqual(self.dueno.rol_en(self.bogota), 'admin')

    # --- banner ---
    def test_banner_aparece_en_sucursal_y_no_en_principal(self):
        self._entrar(self.dueno, self.bogota)
        resp = self.client.get(reverse('dashboard:index'))
        self.assertContains(resp, 'erp-banner-sucursal')
        self.assertContains(resp, 'Volver a Matriz')
        self._entrar(self.dueno, self.matriz)
        resp = self.client.get(reverse('dashboard:index'))
        self.assertNotContains(resp, 'erp-banner-sucursal')

    # --- login ---
    def test_login_del_dueno_no_obliga_a_elegir_empresa(self):
        self.assertEqual(list(self.dueno.empresas_para_login), [self.matriz])
        self.assertEqual(set(self.dueno.empresas_accesibles), {self.matriz, self.bogota, self.cali})

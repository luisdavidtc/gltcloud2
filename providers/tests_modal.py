"""Alta rápida de proveedores desde el modal (lista de proveedores y gasto).
Ejecutar: python manage.py test providers.tests_modal"""
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from platform_admin.models import EmpresaModulo, Modulo
from tenants.models import Empresa

from .models import Proveedor

CustomUser = get_user_model()


class ModalProveedorTests(TestCase):
    def setUp(self):
        self.empresa = Empresa.objects.create(nombre_comercial='Tienda', nit='900', estado='activa')
        self.otra = Empresa.objects.create(nombre_comercial='Otra', nit='901', estado='activa')
        for cod in ('proveedores', 'egresos'):
            m, _ = Modulo.objects.get_or_create(codigo=cod, defaults={'nombre': cod})
            for e in (self.empresa, self.otra):
                EmpresaModulo.objects.update_or_create(empresa=e, modulo=m, defaults={'activo': True})
        self.admin = CustomUser.objects.create_user(username='adm', password='x', role='admin', empresa=self.empresa)
        self.cajero = CustomUser.objects.create_user(username='caj', password='x', role='cajero', empresa=self.empresa)
        self.url = reverse('providers:provider_create_ajax')
        self.datos = {'razon_social': 'Luis David Torres Chavez', 'nit': '6138512', 'ciudad': 'Bogotá', 'celular': '3001112233'}

    def entrar(self, usuario, empresa=None):
        self.client.force_login(usuario)
        s = self.client.session
        s['empresa_activa_id'] = (empresa or self.empresa).pk
        s.save()

    def test_crea_proveedor_de_la_empresa_con_valores_por_defecto(self):
        self.entrar(self.admin)
        r = self.client.post(self.url, self.datos)
        self.assertEqual(r.status_code, 200)
        d = r.json()
        self.assertTrue(d['ok'])
        p = Proveedor.objects.get(pk=d['proveedor']['id'])
        self.assertEqual((p.empresa, p.creado_por, p.estado, p.pais), (self.empresa, self.admin, 'activo', 'Colombia'))
        self.assertEqual(d['proveedor']['nit'], '6138512')

    def test_validaciones_y_sin_duplicar_nit(self):
        self.entrar(self.admin)
        self.client.post(self.url, self.datos)
        r = self.client.post(self.url, self.datos)                       # mismo NIT en la misma empresa
        self.assertEqual(r.status_code, 400)
        self.assertIn('nit', r.json()['errores'])
        r = self.client.post(self.url, {'nit': '123'})                    # falta razón social
        self.assertIn('razon_social', r.json()['errores'])
        r = self.client.post(self.url, {**self.datos, 'nit': '999', 'correo': 'no-es-correo'})
        self.assertIn('correo', r.json()['errores'])
        self.assertEqual(Proveedor.objects.filter(empresa=self.empresa).count(), 1)
        self.assertEqual(self.client.get(self.url).status_code, 405)

    def test_el_mismo_nit_se_permite_en_otra_empresa(self):
        self.entrar(self.admin)
        self.client.post(self.url, self.datos)
        otro = CustomUser.objects.create_user(username='adm2', password='x', role='admin', empresa=self.otra)
        self.entrar(otro, self.otra)
        r = self.client.post(self.url, self.datos)
        self.assertTrue(r.json()['ok'])
        self.assertEqual(Proveedor.objects.filter(nit='6138512').count(), 2)

    def test_sin_permiso_no_crea(self):
        self.entrar(self.cajero)
        self.client.post(self.url, self.datos, HTTP_REFERER='/x/')
        self.assertFalse(Proveedor.objects.exists())

    def test_lista_de_proveedores_abre_el_modal(self):
        self.entrar(self.admin)
        html = self.client.get(reverse('providers:provider_list')).content.decode()
        self.assertIn('data-bs-target="#modalNuevoProveedor"', html)
        self.assertIn('id="formNuevoProveedor"', html)
        self.assertIn('js/providers_modal.js', html)

    def test_gasto_boton_mas_segun_permiso_y_proveedor_nuevo_se_encuentra(self):
        self.entrar(self.admin)
        html = self.client.get(reverse('ingresos_egresos:gasto_create')).content.decode()
        self.assertIn('data-bs-target="#modalNuevoProveedor"', html)
        self.client.post(self.url, self.datos)
        # se encuentra por nombre, por NIT y por documento
        buscar = lambda q: self.client.get(reverse('ingresos_egresos:proveedor_buscar') + '?q=' + q).json()['resultados']
        self.assertEqual(len(buscar('Torres')), 1)
        self.assertEqual(len(buscar('6138512')), 1)
        Proveedor.objects.filter(nit='6138512').update(documento='1020304050')
        self.assertEqual(len(buscar('10203040')), 1)
        # el cajero (sin proveedores.crear) no ve el botón +
        self.entrar(self.cajero)
        html = self.client.get(reverse('ingresos_egresos:gasto_create')).content.decode()
        self.assertNotIn('data-bs-target="#modalNuevoProveedor"', html)

from django.test import TestCase
from django.urls import reverse

from accounts.models import CustomUser
from core.modulos import empresa_tiene_modulo
from inventory.forms import ProductForm
from tenants.models import Empresa, ModalidadComercial, Plan, Suscripcion
from tenants.programas import MODALIDADES, Programa
from tenants.saas_services import guardar_usuario_local
from .forms import EmpresaForm
from .models import EmpresaModulo, Modulo


class ComercialTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = CustomUser.objects.create_superuser('plataforma', 'admin@example.com', 'test123')
        cls.empresa = Empresa.objects.create(nombre_comercial='Casa', nit='01', programa=Programa.TIENDA)
        cls.otra = Empresa.objects.create(nombre_comercial='Local', nit='02', empresa_principal=cls.empresa)
        cls.usuario = CustomUser.objects.create_user('usuario', empresa=cls.empresa, role='admin')
        cls.venta = Modulo.objects.get(codigo='ventas')
        EmpresaModulo.objects.create(empresa=cls.empresa, modulo=cls.venta)
        cls.datos = dict(programa='comercial', modalidad='tienda_sencilla', nit='03',
                         representante_legal='Ana', admin_username='ana', admin_email='ana@example.com')

    def setUp(self):
        self.client.force_login(self.admin)

    def url(self, name):
        return reverse('platform_admin:' + name, args=[self.empresa.pk])

    def test_alta(self):
        url = reverse('platform_admin:alta_programa')
        r = self.client.get(url)
        for label in ['GLT Comercial', 'GLT Gastro', 'GLT Clínica', 'Modalidad comercial']:
            self.assertContains(r, label)
        for programa, modalidad in [('comercial', ''), ('comercial', 'inventada'),
                                     ('farmacia', ''), ('gastronomia', 'mayorista')]:
            self.assertEqual(self.client.post(url, dict(self.datos, programa=programa, modalidad=modalidad)).status_code, 200)
            self.assertFalse(Empresa.objects.filter(nit='03').exists())
        for i, modalidad in enumerate(MODALIDADES):
            nit = str(100+i)
            data = dict(self.datos, modalidad=modalidad, nit=nit, admin_username='ana'+nit,
                        admin_email=f'ana{nit}@example.com')
            self.assertEqual(self.client.post(url, data).status_code, 302)
            empresa = Empresa.objects.get(nit=nit)
            self.assertEqual(empresa.modalidad_comercial_id, modalidad)
            self.assertEqual(empresa.producto_contratado, 'GLT Comercial')
            self.assertTrue(empresa_tiene_modulo(empresa, 'ventas'))
            self.assertEqual(empresa_tiene_modulo(empresa, 'reparaciones'), modalidad == Programa.SERVICIOS)
            self.assertEqual(empresa_tiene_modulo(empresa, 'mayorista'), modalidad == Programa.MAYORISTA)

    def test_cambio_conserva_contrato_y_matriz(self):
        contrato = Suscripcion.objects.create(empresa=self.empresa, plan=Plan.objects.get(codigo='prueba'))
        url = self.url('asignar_programa')
        data = dict(programa='comercial', modalidad='ventas_servicios')
        self.assertEqual(self.client.post(url, data).status_code, 302)
        self.empresa.refresh_from_db()
        self.assertEqual(self.empresa.modalidad_comercial_id, Programa.SERVICIOS)
        self.assertEqual(self.empresa.suscripciones.get(), contrato)
        self.assertEqual(self.empresa.sucursales.get(), self.otra)
        self.assertEqual(self.empresa.modulos_activos.count(), 1)
        self.client.post(url, dict(data, aplicar='on'))
        self.assertTrue(empresa_tiene_modulo(self.empresa, 'reparaciones'))
        self.assertFalse(empresa_tiene_modulo(self.otra, 'reparaciones'))
        self.assertContains(self.client.get(self.url('empresa_detail')), 'Tienda de ventas y servicios')

    def test_plantilla_no_retroactiva(self):
        url = reverse('platform_admin:modalidades')
        self.assertContains(self.client.get(url), 'Módulos predeterminados')
        modulo = Modulo.objects.get(codigo='reportes')
        plantilla = ModalidadComercial.objects.get(pk=Programa.TIENDA)
        self.client.post(url, {'modalidad': plantilla.pk, 'modulos': [modulo.pk]})
        self.assertEqual(plantilla.modulos.get(), modulo)
        self.assertTrue(empresa_tiene_modulo(self.empresa, 'ventas'))
        self.assertFalse(empresa_tiene_modulo(self.empresa, 'reportes'))
        self.client.post(reverse('platform_admin:alta_programa'), self.datos)
        nueva = Empresa.objects.get(nit='03')
        self.assertTrue(empresa_tiene_modulo(nueva, 'reportes'))
        self.assertFalse(empresa_tiene_modulo(nueva, 'ventas'))

    def test_modulos_validados_por_empresa(self):
        url = self.url('empresa_modulos')
        self.assertContains(self.client.get(url), 'Precios mayoristas')
        for invalido in ['abc', '99999999', Modulo.objects.get(codigo='gastronomia').pk]:
            self.client.post(url, {'modulos': [invalido]})
            self.assertTrue(empresa_tiene_modulo(self.empresa, 'ventas'))
        self.client.post(url, {'modulos': [self.venta.pk]})
        self.assertNotIn('precio_mayorista', ProductForm(empresa=self.empresa).fields)
        self.assertIn('precio_mayorista', ProductForm(empresa=self.otra).fields)
        self.assertFalse(self.otra.modulos_activos.exists())

    def test_limites_locales(self):
        url = self.url('empresa_limites')
        self.assertEqual(self.client.post(url, dict(limite_usuarios=1, limite_sucursales=0)).status_code, 200)
        self.assertEqual(self.client.post(url, dict(limite_usuarios=1, limite_sucursales=1)).status_code, 302)
        self.empresa.refresh_from_db()
        with self.assertRaises(ValueError):
            guardar_usuario_local(CustomUser(username='otro', empresa=self.empresa))
        guardar_usuario_local(CustomUser(username='otro', empresa=self.otra))
        form = EmpresaForm({'empresa_principal': self.empresa.pk})
        self.assertIn('empresa_principal', form.errors)
        self.assertNotIn('empresa_principal', EmpresaForm({'empresa_principal': self.empresa.pk}, instance=self.otra).errors)

    def test_solo_superadministrador(self):
        self.client.force_login(self.usuario)
        for url in [reverse('platform_admin:modalidades'), self.url('empresa_limites'),
                    self.url('asignar_programa'), self.url('empresa_modulos')]:
            self.assertEqual(self.client.post(url, self.datos).status_code, 403)

    def test_pos_oculta_tarifa_sin_borrar_precio(self):
        from inventory.models import Category, Product

        vendedor = CustomUser.objects.create_user('venta', empresa=self.empresa, role='vendedor')
        self.client.force_login(vendedor)
        categoria = Category.objects.create(empresa=self.empresa, nombre='General')
        producto = Product.objects.create(empresa=self.empresa, categoria=categoria, nombre='Caja', codigo='CX')
        local = producto.para_empresa(self.empresa)
        local.precio_mayorista = 100
        local.save(update_fields=['precio_mayorista'])
        modulo = Modulo.objects.get(codigo='mayorista')
        for activo in (True, False, True):
            EmpresaModulo.objects.update_or_create(
                empresa=self.empresa, modulo=modulo, defaults={'activo': activo},
            )
            resultado = self.client.get(reverse('sales:product_search'), {'page': 1})
            self.assertEqual(resultado.status_code, 200)
            precios = resultado.json()['resultados'][0]['precios_configurados']
            self.assertEqual('mayorista' in precios, activo)

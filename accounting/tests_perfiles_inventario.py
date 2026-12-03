from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from inventory.models import Category, Product, TipoIVA
from platform_admin.models import EmpresaModulo, Modulo
from tenants.models import Empresa

from .models import PerfilContableInventario
from .perfiles import resolver_perfil
from .services import sembrar_plan_cuentas


class PerfilesInventarioTests(TestCase):
    def setUp(self):
        self.empresa = Empresa.objects.create(nombre_comercial='Empresa perfil', nit='PERFIL-A', estado='activa')
        self.otra = Empresa.objects.create(nombre_comercial='Empresa ajena', nit='PERFIL-B', estado='activa')
        self.dueno = get_user_model().objects.create_user('perfil-dueno', empresa=self.empresa, role='admin', es_dueno=True)
        for codigo in ('inventario', 'contabilidad'):
            modulo, _ = Modulo.objects.get_or_create(codigo=codigo, defaults={'nombre': codigo})
            EmpresaModulo.objects.update_or_create(empresa=self.empresa, modulo=modulo, defaults={'activo': True})
        sembrar_plan_cuentas(self.empresa)
        sembrar_plan_cuentas(self.otra)
        self.categoria = Category.objects.create(empresa=self.empresa, nombre='Accesorios')
        self.ajena = Category.objects.create(empresa=self.otra, nombre='Otra categoría')
        self.client.force_login(self.dueno)

    def test_configura_categoria_y_personaliza_desde_formulario_de_producto(self):
        url = reverse('accounting:perfiles_inventario')
        ingresos = self.empresa.cuentas_contables.get(codigo='4135')
        respuesta = self.client.post(url, {'categoria': self.categoria.pk, 'ingresos': ingresos.pk,
                                           'tipo_iva': TipoIVA.GRAVADO, 'tarifa_iva': '19'})
        self.assertEqual(respuesta.status_code, 302)
        alta = reverse('inventory:product_create')
        datos = {'nombre': 'Accesorio', 'codigo': 'PERFIL-1', 'categoria': self.categoria.pk,
                 'stock': '0', 'stock_minimo': '0', 'precio_compra': '100', 'precio_venta': '150',
                 'editar_perfil_contable': '1', 'perfil_contable-cuenta_interna': 'ACCES-01'}
        self.assertContains(self.client.get(alta), 'Información contable y tributaria')
        respuesta = self.client.post(alta, datos)
        self.assertEqual(respuesta.status_code, 302)
        producto = Product.objects.get(empresa=self.empresa, codigo='PERFIL-1')
        efectivo = resolver_perfil(self.empresa, producto)
        self.assertEqual(efectivo['ingresos'], (ingresos, 'Categoría'))
        self.assertEqual(efectivo['cuenta_interna'], ('ACCES-01', 'Producto'))
        self.assertEqual(efectivo['tarifa_iva'], (19, 'Categoría'))
        self.assertNotEqual(resolver_perfil(self.otra, producto)['ingresos'][0], ingresos)

        editar = reverse('inventory:product_update', args=[producto.pk])
        cuenta_ajena = self.otra.cuentas_contables.get(codigo='4135')
        respuesta = self.client.post(editar, {**datos, 'perfil_contable-ingresos': cuenta_ajena.pk})
        self.assertEqual(respuesta.status_code, 200)
        self.assertIn('ingresos', respuesta.context['perfil_contable'].errors)
        self.assertIsNone(PerfilContableInventario.objects.get(empresa=self.empresa, producto=producto).ingresos_id)

    def test_categoria_ajena_y_tarifa_incompatible_se_rechazan(self):
        url = reverse('accounting:perfiles_inventario')
        self.assertEqual(self.client.get(url, {'categoria': self.ajena.pk}).status_code, 404)
        respuesta = self.client.post(url, {'categoria': self.categoria.pk, 'tipo_iva': TipoIVA.EXENTO, 'tarifa_iva': '19'})
        self.assertEqual(respuesta.status_code, 200)
        self.assertIn('tarifa_iva', respuesta.context['perfil_contable'].errors)
        self.assertFalse(PerfilContableInventario.objects.exists())

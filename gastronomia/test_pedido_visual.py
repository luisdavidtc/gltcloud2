from django.urls import reverse

from core.modulos import DEPENDENCIAS_GASTRONOMIA
from gastronomia.models import ConfiguracionGastronomica, ConfiguracionSalon, PlatoMenu, ZonaSalon, MesaSalon, PedidoSalon, ComandaSalon
from inventory.tests_kardex import BaseKardex
from inventory.models import ProductoEmpresa
from platform_admin.models import EmpresaModulo, Modulo
from sales.models import Sale


class PedidoVisualTests(BaseKardex):
    def setUp(self):
        super().setUp()
        for codigo in {'gastronomia', *DEPENDENCIAS_GASTRONOMIA}:
            modulo, _ = Modulo.objects.get_or_create(codigo=codigo, defaults={'nombre': codigo})
            EmpresaModulo.objects.update_or_create(empresa=self.matriz, modulo=modulo, defaults={'activo': True})
        self.plato = PlatoMenu.objects.create(producto_empresa=self.pe())
        self.plato.producto_empresa.producto.nombre = 'Bandeja paisa'
        self.plato.producto_empresa.producto.save(update_fields=['nombre'])
        ConfiguracionGastronomica.objects.create(empresa=self.matriz, modalidades=['mesa', 'llevar'])
        ConfiguracionSalon.objects.create(empresa=self.matriz, activo=True)
        zona = ZonaSalon.objects.create(empresa=self.matriz, nombre='Salón')
        self.mesa = MesaSalon.objects.create(zona=zona, nombre='Mesa 1')
        self.url = reverse('gastronomia:pedido')

    def test_catalogo_formatos_y_navegacion_segun_modalidad(self):
        respuesta = self.client.get(self.url)
        self.assertEqual(respuesta.status_code, 200)
        self.assertContains(respuesta, 'Bandeja paisa')
        self.assertContains(respuesta, '$2.000')
        self.assertContains(respuesta, 'Mesas')
        self.assertContains(respuesta, 'Cocina')
        self.assertNotContains(respuesta, 'None')
        # Llevar carece de un flujo gastronómico propio y no se presenta como operativo.
        self.assertNotContains(respuesta, '>Para llevar</a>')
        self.assertContains(respuesta, 'aria-label="Abrir configuración gastronómica"')

    def test_agregar_suma_restar_quita_y_no_crea_comandas_ni_ventas(self):
        self.client.post(self.url, {'accion': 'agregar', 'plato': self.plato.pk})
        self.client.post(self.url, {'accion': 'agregar', 'plato': self.plato.pk})
        respuesta = self.client.get(self.url)
        self.assertEqual(respuesta.context['detalle'][0]['cantidad'], 2)
        linea = respuesta.context['detalle'][0]['id']
        self.client.post(self.url, {'accion': 'restar', 'linea': linea})
        self.assertEqual(self.client.get(self.url).context['detalle'][0]['cantidad'], 1)
        self.client.post(self.url, {'accion': 'eliminar', 'linea': linea})
        self.assertFalse(self.client.get(self.url).context['detalle'])
        self.assertFalse(PedidoSalon.objects.exists())
        self.assertFalse(ComandaSalon.objects.exists())
        self.assertFalse(Sale.objects.filter(empresa=self.matriz).exists())

    def test_notas_existentes_buscador_y_categorias_se_muestran(self):
        self.client.post(self.url, {'accion': 'agregar', 'plato': self.plato.pk})
        linea = self.client.get(self.url).context['detalle'][0]['id']
        self.client.post(self.url, {'accion': 'guardar', 'linea': linea, 'cantidad': 1, 'indicaciones': 'Sin cebolla'})
        self.assertContains(self.client.get(self.url), 'Sin cebolla')
        self.assertContains(self.client.get(self.url), 'Buscar plato o bebida')
        respuesta = self.client.get(self.url)
        self.assertTrue(respuesta.context['categorias'], repr(respuesta.context['categorias']))
        self.assertContains(respuesta, respuesta.context['categorias'][0][1])

    def test_aislamiento_por_empresa_y_opcion_no_valida_de_menu(self):
        pe_ajeno = ProductoEmpresa.objects.get(producto=self.prod_ajeno, empresa=self.ajena)
        plato_ajeno = PlatoMenu.objects.create(producto_empresa=pe_ajeno)
        respuesta = self.client.post(self.url, {'accion': 'agregar', 'plato': plato_ajeno.pk})
        self.assertEqual(respuesta.status_code, 404)
        self.assertNotContains(self.client.get(self.url), 'Producto ajeno')

    def test_vendedor_no_ve_engranaje_ni_accede_a_configuracion(self):
        self.entrar(self.vendedor)
        respuesta = self.client.get(self.url)
        self.assertNotContains(respuesta, 'aria-label="Abrir configuración gastronómica"')
        self.assertNotEqual(self.client.get(reverse('gastronomia:configuracion')).status_code, 200)

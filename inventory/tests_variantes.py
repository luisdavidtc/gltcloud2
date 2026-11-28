"""Integración de SKU de variantes con el catálogo y la reserva real."""

import json

from django.urls import reverse

from inventory.models import MovimientoInventario, Product, ProductoEmpresa
from platform_admin.models import EmpresaModulo, Modulo
from providers.models import Proveedor
from purchases.models import Compra, ItemCompra
from purchases.services import confirmar_compra
from tienda import services
from tienda.tests import TiendaBase


class VariantesTests(TiendaBase):
    def setUp(self):
        super().setUp()
        self.entrar(self.admin_a, self.a)
        modulo, _ = Modulo.objects.get_or_create(codigo='compras', defaults={'nombre': 'Compras'})
        EmpresaModulo.objects.update_or_create(empresa=self.a, modulo=modulo, defaults={'activo': True})
        self.base = self.pa_oculto.producto
        self.filas = [
            {'atributos': {'color': 'Negro', 'talla': 'M'}, 'codigo': 'CAM-M-N', 'barras': '7701234',
             'precio': '33000', 'costo': '12000', 'stock': '5', 'activo': True, 'visible': True},
            {'atributos': {'color': 'Blanco', 'talla': 'L'}, 'codigo': 'CAM-L-B', 'barras': '',
             'precio': '35000', 'costo': '14000', 'stock': '3', 'activo': True, 'visible': True},
        ]

    def guardar(self, nombre_url, filas, args=(), codigo=None):
        datos = {
            'nombre': self.base.nombre, 'categoria': self.base.categoria_id, 'codigo': codigo or self.base.codigo,
            'stock': '0' if codigo else str(self.pa_oculto.stock), 'stock_minimo': '0',
            'precio_compra': '1000', 'precio_venta': '50000',
            'variantes_json': json.dumps(filas),
        }
        return self.client.post(reverse(nombre_url, args=args), datos)

    def test_editar_crea_skus_y_pedido_descuenta_el_sku_exacto(self):
        respuesta = self.guardar('inventory:product_update', self.filas, [self.base.pk])
        self.assertEqual(respuesta.status_code, 302, getattr(respuesta.context, 'errors', ''))
        negro = Product.objects.get(empresa=self.a, codigo='CAM-M-N')
        blanco = Product.objects.get(empresa=self.a, codigo='CAM-L-B')
        self.assertEqual(negro.producto_base_id, self.base.pk)
        self.assertEqual(MovimientoInventario.objects.get(empresa=self.a, producto=negro).cantidad, 5)
        self.assertEqual(self.stock(self.pa_oculto), 5)
        consulta = self.client.get(reverse('purchases:product_search'), {'q': '7701234'}).json()['resultados']
        self.assertEqual([p['id'] for p in consulta], [negro.pk])
        reporte = self.client.get(reverse('inventory:product_list'), {'color': 'negro', 'talla': 'm'})
        self.assertContains(reporte, 'CAM-M-N')
        self.assertNotContains(reporte, 'CAM-L-B')
        ficha = reverse('tienda_publica:producto', args=[self.a.slug, negro.pk])
        self.assertContains(self.client.get(ficha), 'Variantes disponibles')
        pedido, creado = services.crear_pedido(self.a, {negro.pk: 5}, self.datos())
        self.assertTrue(creado)
        self.assertEqual(pedido.items.get().producto_id, negro.pk)
        self.assertEqual(ProductoEmpresa.objects.get(empresa=self.a, producto=negro).stock, 0)
        self.assertEqual(ProductoEmpresa.objects.get(empresa=self.a, producto=blanco).stock, 3)
        self.assertEqual(self.client.get(ficha).status_code, 404)
        ficha_blanca = reverse('tienda_publica:producto', args=[self.a.slug, blanco.pk])
        self.assertNotContains(self.client.get(ficha_blanca), 'Variantes disponibles')

    def test_compra_repone_solamente_la_referencia_elegida(self):
        self.assertEqual(self.guardar('inventory:product_update', self.filas, [self.base.pk]).status_code, 302)
        negro = Product.objects.get(empresa=self.a, codigo='CAM-M-N')
        blanco = Product.objects.get(empresa=self.a, codigo='CAM-L-B')
        proveedor = Proveedor.objects.create(empresa=self.a, razon_social='Textiles', nit='900111111')
        compra = Compra.objects.create(
            empresa=self.a, proveedor=proveedor, creado_por=self.admin_a, forma_pago=Compra.FormaPago.CREDITO,
        )
        ItemCompra.objects.create(compra=compra, producto=negro, cantidad=2, costo_unitario=13000)
        confirmar_compra(compra, usuario=self.admin_a)
        self.assertEqual(negro.disponibilidad_en(self.a).stock, 7)
        self.assertEqual(blanco.disponibilidad_en(self.a).stock, 3)
        self.assertEqual(self.base.disponibilidad_en(self.a).stock, 5)

    def test_crear_desde_el_formulario_y_no_duplicar_combinaciones(self):
        self.assertContains(self.client.get(reverse('inventory:product_create')), 'Agregar variantes')
        duplicada = {**self.filas[0], 'codigo': 'X', 'atributos': {'color': 'NEGRO', 'talla': 'm'}}
        respuesta = self.guardar('inventory:product_create', [self.filas[0], duplicada], codigo='NUEVO')
        self.assertContains(respuesta, 'La combinación se repite.')
        self.assertFalse(Product.objects.filter(empresa=self.a, codigo='NUEVO').exists())
        self.assertEqual(self.guardar('inventory:product_create', self.filas, codigo='NUEVO').status_code, 302)
        base = Product.objects.get(empresa=self.a, codigo='NUEVO')
        self.assertEqual(base.variantes.count(), 2)
        self.assertEqual(base.disponibilidad_en(self.a).stock, 0)

    def test_rechaza_editar_una_variante_ajena(self):
        fila = {**self.filas[0], 'id': self.pb_visible.producto_id}
        respuesta = self.guardar('inventory:product_update', [fila], [self.base.pk])
        self.assertContains(respuesta, 'La referencia no pertenece a este producto.')

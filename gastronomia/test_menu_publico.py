import json

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from inventory.models import Category, Product
from platform_admin.models import EmpresaModulo, Modulo
from tenants.models import Empresa

from .models import (
    ComandaSalon, ConfiguracionMenuDigital, ConfiguracionSalon, EstacionPreparacion,
    LineaSalon, MesaSalon, PedidoSalon, PlatoMenu, ZonaSalon,
)


class MenuQRTests(TestCase):
    def setUp(self):
        self.empresa = Empresa.objects.create(nombre_comercial='Fogón QR', nit='900123450')
        for codigo in ('gastronomia', 'inventario', 'ventas', 'caja'):
            modulo, _ = Modulo.objects.get_or_create(codigo=codigo, defaults={'nombre': codigo})
            EmpresaModulo.objects.get_or_create(empresa=self.empresa, modulo=modulo, defaults={'activo': True})
        self.admin = get_user_model().objects.create_user(
            'admin-qr', password='Test-Password-123!', role='admin', empresa=self.empresa,
        )
        self.zona = ZonaSalon.objects.create(empresa=self.empresa, nombre='Salón')
        self.mesa = MesaSalon.objects.create(zona=self.zona, nombre='Mesa 1', capacidad=4)
        ConfiguracionSalon.objects.create(empresa=self.empresa, activo=True)
        ConfiguracionMenuDigital.objects.create(empresa=self.empresa, activo=True)
        categoria = Category.objects.create(empresa=self.empresa, nombre='Platos')
        producto = Product.objects.create(
            empresa=self.empresa, categoria=categoria, nombre='Bandeja paisa',
            codigo='qr-bandeja', inventariable=False,
        )
        producto.compartir_con([self.empresa])
        pe = producto.para_empresa(self.empresa)
        pe.precio_venta = 40000
        pe.save(update_fields=['precio_venta'])
        self.plato = PlatoMenu.objects.create(producto_empresa=pe, estacion=EstacionPreparacion.COCINA)
        self.url = reverse('gastronomia:menu_qr', args=[self.mesa.qr_token])

    def _iniciar_cliente(self):
        self.client.get(self.url)
        return self.client.post(self.url, {
            'accion': 'identificar', 'nombre': 'Camila', 'comensales': 2,
        })

    def test_pedido_publico_usa_precio_servidor_y_espera_confirmacion(self):
        self.assertEqual(self._iniciar_cliente().status_code, 302)
        respuesta = self.client.post(self.url, {
            'accion': 'pedido',
            'items': json.dumps([{'id': self.plato.pk, 'cantidad': 2, 'nota': 'Sin cebolla', 'precio': 1}]),
        })
        self.assertEqual(respuesta.status_code, 200, respuesta.content)
        linea = LineaSalon.objects.get()
        self.assertEqual(linea.precio, 40000)
        self.assertEqual(linea.estado_qr, LineaSalon.EstadoQR.PENDIENTE)
        self.assertEqual(linea.indicaciones, 'Sin cebolla')
        self.assertFalse(ComandaSalon.objects.exists())

    def test_personal_confirma_y_crea_comanda_existente(self):
        self._iniciar_cliente()
        self.client.post(self.url, {
            'accion': 'pedido', 'items': json.dumps([{'id': self.plato.pk, 'cantidad': 1, 'nota': ''}]),
        })
        linea = LineaSalon.objects.get()
        self.client.force_login(self.admin)
        respuesta = self.client.post(reverse('gastronomia:resolver_linea_qr', args=[linea.pk]), {
            'accion': 'confirmar', 'cantidad': 1, 'indicaciones': '',
        })
        self.assertEqual(respuesta.status_code, 302)
        linea.refresh_from_db()
        self.assertEqual(linea.estado_qr, LineaSalon.EstadoQR.CONFIRMADA)
        self.assertIsNotNone(linea.comanda_id)
        self.assertEqual(ComandaSalon.objects.count(), 1)

    def test_mensajero_solo_ve_y_confirma_su_mesa(self):
        self._iniciar_cliente()
        self.client.post(self.url, {
            'accion': 'pedido', 'items': json.dumps([{'id': self.plato.pk, 'cantidad': 1, 'nota': ''}]),
        })
        propia = LineaSalon.objects.get()
        otro_mostrador = MesaSalon.objects.create(zona=self.zona, nombre='Mesa 2', mesero_asignado=self.admin)
        otro_pedido = PedidoSalon.objects.create(
            empresa=self.empresa, mesa=otro_mostrador, mesero=self.admin, origen_qr=True,
        )
        otra_linea = LineaSalon.objects.create(
            pedido=otro_pedido, plato=self.plato, nombre='Bandeja paisa', precio=40000,
            cantidad=1, estado_qr=LineaSalon.EstadoQR.PENDIENTE,
        )
        mesero = get_user_model().objects.create_user(
            'mesero-qr', password='Test-Password-123!', role='mesero', empresa=self.empresa,
        )
        self.mesa.mesero_asignado = mesero
        self.mesa.save(update_fields=['mesero_asignado'])
        self.client.force_login(mesero)
        pendientes = self.client.get(reverse('gastronomia:pedidos_qr_pendientes'))
        self.assertEqual(pendientes.status_code, 200)
        self.assertContains(pendientes, f'value="{propia.pk}"')
        self.assertNotContains(pendientes, f'value="{otra_linea.pk}"')
        rechazada = self.client.post(reverse('gastronomia:resolver_linea_qr', args=[otra_linea.pk]), {
            'accion': 'confirmar', 'cantidad': 1, 'indicaciones': '',
        })
        self.assertEqual(rechazada.status_code, 403)

    def test_token_no_expone_menu_de_otra_empresa(self):
        otra = Empresa.objects.create(nombre_comercial='Otro restaurante', nit='900123451')
        categoria = Category.objects.create(empresa=otra, nombre='Privado')
        Product.objects.create(empresa=otra, categoria=categoria, nombre='Plato secreto', codigo='secreto')
        self._iniciar_cliente()
        respuesta = self.client.get(self.url)
        self.assertContains(respuesta, 'Bandeja paisa')
        self.assertNotContains(respuesta, 'Plato secreto')
        self.assertEqual(self.client.get(reverse('gastronomia:menu_qr', args=['token-invalido'])).status_code, 404)

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from platform_admin.models import EmpresaModulo, Modulo
from tenants.models import Empresa

from .models import ComandaSalon, MesaSalon, PedidoSalon, PlatoMenu, ZonaSalon


class SalonTests(TestCase):
    def setUp(self):
        self.empresa = Empresa.objects.create(nombre_comercial='La Terraza', nit='800123-2', estado='activa')
        for codigo in ('gastronomia', 'ventas', 'inventario', 'caja'):
            modulo, _ = Modulo.objects.get_or_create(codigo=codigo, defaults={'nombre': codigo})
            EmpresaModulo.objects.create(empresa=self.empresa, modulo=modulo)
        self.admin = get_user_model().objects.create_user('admin', role='admin', empresa=self.empresa)
        self.mesero = get_user_model().objects.create_user('mesero', role='vendedor', empresa=self.empresa)
        self.client.force_login(self.admin)

    def test_plano_posicion_y_pedido_unico(self):
        self.client.post(reverse('gastronomia:plano'), {'accion': 'zona', 'nombre': 'Terraza'})
        zona = ZonaSalon.objects.get(empresa=self.empresa)
        url = reverse('gastronomia:zona', args=[zona.pk])
        self.assertRedirects(self.client.post(url, {
            'accion': 'mesa', 'nombre': 'Mesa 1', 'capacidad': 4, 'fila': 1, 'columna': 1,
        }), url)
        mesa = zona.mesas.get()
        self.assertContains(self.client.get(url), 'Disponible')
        self.client.post(reverse('gastronomia:mover_mesa', args=[mesa.pk]), {'fila': 2, 'columna': 3})
        mesa.refresh_from_db()
        self.assertEqual((mesa.fila, mesa.columna), (2, 3))

        self.client.force_login(self.mesero)
        abrir = reverse('gastronomia:abrir_mesa', args=[mesa.pk])
        for _ in range(2):
            self.assertEqual(self.client.post(abrir).status_code, 302)
        pedido = PedidoSalon.objects.get(mesa=mesa)
        self.assertEqual(pedido.mesero, self.mesero)
        self.assertContains(self.client.get(url), 'Ocupada')
        self.assertContains(self.client.get(reverse('gastronomia:pedido_salon', args=[pedido.pk])), 'Pedido guardado')

    def test_operacion_aislada_de_otra_empresa(self):
        otra = Empresa.objects.create(nombre_comercial='El Salón', nit='988111-2')
        zona = ZonaSalon.objects.create(empresa=otra, nombre='Salón')
        mesa = MesaSalon.objects.create(zona=zona, nombre='Mesa 1')
        self.assertEqual(self.client.post(reverse('gastronomia:abrir_mesa', args=[mesa.pk])).status_code, 404)
        self.assertEqual(self.client.get(reverse('gastronomia:zona', args=[zona.pk])).status_code, 404)
        self.assertFalse(PedidoSalon.objects.exists())


    def test_tablero_y_comandas_solo_envian_lineas_nuevas(self):
        menu = reverse('gastronomia:menu')
        for nombre, estacion in (('Arroz', 'cocina'), ('Jugo', 'bar')):
            self.assertRedirects(self.client.post(menu, {
                'nombre': nombre, 'categoria': 'Carta', 'precio': '5000', 'estacion': estacion,
                'visible': 'on',
            }), menu)
        self.client.post(reverse('gastronomia:abrir_para_llevar'))
        pedido = PedidoSalon.objects.get()
        url = reverse('gastronomia:pedido_salon', args=[pedido.pk])
        for plato in PlatoMenu.objects.all():
            self.assertRedirects(self.client.post(url, {
                'accion': 'agregar', 'plato': plato.pk, 'cantidad': 2, 'indicaciones': 'Sin azúcar',
            }), url)
        for _ in range(2):
            self.assertRedirects(self.client.post(url, {'accion': 'enviar'}), url)
        self.assertEqual(ComandaSalon.objects.filter(pedido=pedido).count(), 2)
        tablero = reverse('gastronomia:panel')
        respuesta = self.client.get(tablero)
        self.assertContains(respuesta, 'En cocina')
        self.assertContains(respuesta, 'Preparando bar')
        self.assertContains(respuesta, 'Sin azúcar')
        self.assertContains(respuesta, url)
        for comanda in pedido.comandas.all():
            estacion = reverse('gastronomia:estacion', args=[comanda.estacion])
            self.assertRedirects(self.client.post(estacion, {'comanda': comanda.pk}), estacion)
            self.assertContains(
                self.client.get(reverse('gastronomia:ticket_comanda', args=[comanda.pk])), 'Imprimir comanda',
            )
        self.assertContains(self.client.get(tablero), 'Listo')

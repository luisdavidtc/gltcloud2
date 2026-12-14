from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from platform_admin.models import EmpresaModulo
from tenants.models import Empresa
from tenants.programas import Programa, destino_programa

from .models import PlatoMenu


class ProgramaRestauranteTests(TestCase):
    def test_alta_configuracion_y_pedido_del_mesero(self):
        usuarios = get_user_model()
        superadmin = usuarios.objects.create_superuser('plataforma', 'plataforma@example.com', 'Clave8459')
        self.client.force_login(superadmin)
        alta = reverse('platform_admin:alta_programa')
        datos = {
            'nit': '900555123', 'representante_legal': 'Ana Pérez',
            'admin_username': 'ana', 'admin_email': 'ana@example.com',
        }
        self.assertContains(self.client.post(alta, {**datos, 'programa': Programa.FARMACIA}), 'próxima fase')
        self.assertFalse(Empresa.objects.filter(nit=datos['nit']).exists())
        self.assertEqual(self.client.post(alta, {**datos, 'programa': Programa.GASTRONOMIA}).status_code, 302)
        empresa = Empresa.objects.get(nit=datos['nit'])
        self.assertEqual(destino_programa(empresa), 'gastronomia:inicio')
        self.assertSetEqual(
            set(EmpresaModulo.objects.filter(empresa=empresa).values_list('modulo__codigo', flat=True)),
            {'gastronomia', 'ventas', 'inventario', 'caja', 'clientes'},
        )
        duena = usuarios.objects.get(username='ana')
        duena.debe_cambiar_password = False
        duena.save(update_fields=['debe_cambiar_password'])
        self.client.force_login(duena)
        inicio = reverse('gastronomia:inicio')
        menu = reverse('gastronomia:menu')
        self.assertContains(self.client.get(inicio), 'Configura tu restaurante')
        self.assertRedirects(self.client.post(inicio, {'nombre_comercial': 'La Esquina'}), menu)
        self.assertRedirects(self.client.post(menu, {
            'nombre': 'Arepa', 'categoria': 'Platos', 'precio': '10000', 'visible': 'on',
        }), menu)
        plato = PlatoMenu.objects.get()
        receta = reverse('gastronomia:receta_version', args=[plato.producto_empresa_id])
        self.assertContains(self.client.get(menu), receta)

        mesero = usuarios.objects.create_user('mesero', role='vendedor', empresa=empresa)
        self.client.force_login(mesero)
        pedido = reverse('gastronomia:pedido')
        self.assertRedirects(self.client.get(inicio), pedido)
        self.assertContains(self.client.get(pedido), 'Arepa')
        self.assertRedirects(self.client.post(pedido, {'accion': 'agregar', 'plato': plato.pk}), pedido)
        linea = self.client.get(pedido).context['detalle'][0]['id']
        self.assertRedirects(self.client.post(pedido, {
            'accion': 'guardar', 'linea': linea, 'cantidad': 2, 'indicaciones': 'Sin cebolla',
        }), pedido)
        respuesta = self.client.get(pedido)
        self.assertContains(respuesta, 'Sin cebolla')
        self.assertEqual(respuesta.context['total'], 20000)
        self.assertRedirects(self.client.post(pedido, {'accion': 'quitar', 'linea': linea}), pedido)
        self.assertFalse(self.client.get(pedido).context['detalle'])
        self.assertNotEqual(self.client.get(menu).status_code, 200)

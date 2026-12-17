from django.test import Client, TestCase
from django.urls import reverse

from accounts.models import CustomUser
from inventory.models import Category, Product

from .models import AccesoCobroSalon, ConfiguracionSalon, MesaSalon, ZonaSalon
from core.modulos import DEPENDENCIAS_GASTRONOMIA
from platform_admin.models import EmpresaModulo, Modulo
from tenants.models import Empresa


class PersonalYCartaTests(TestCase):
    def setUp(self):
        self.empresa = Empresa.objects.create(nombre_comercial='Meseros y carta', nit='901-1')
        self.otra = Empresa.objects.create(nombre_comercial='Otro local', nit='901-2')
        self.user = CustomUser.objects.create_user(
            'dueno-carta', empresa=self.empresa, role=CustomUser.Roles.ADMIN, es_dueno=True,
        )
        self.client.force_login(self.user)
        for codigo in {'gastronomia', *DEPENDENCIAS_GASTRONOMIA}:
            modulo, _ = Modulo.objects.get_or_create(codigo=codigo, defaults={'nombre': codigo})
            EmpresaModulo.objects.create(empresa=self.empresa, modulo=modulo)

    def test_alta_sin_correo_inicio_y_permisos(self):
        ConfiguracionSalon.objects.create(empresa=self.empresa, activo=True)
        zona = ZonaSalon.objects.create(empresa=self.empresa, nombre='Salón')
        mesa = MesaSalon.objects.create(zona=zona, nombre='Mesa 1')
        url = reverse('gastronomia:personal')
        respuesta = self.client.post(url, {'nombre': 'Carlos García'})
        acceso = respuesta.context['acceso']
        mesero = CustomUser.objects.get(username=acceso['usuario'])
        self.assertEqual(mesero.email, '')
        self.assertEqual(mesero.role, CustomUser.Roles.MESERO)
        self.assertTrue(mesero.check_password(acceso['clave']))
        self.assertIn('no-store', respuesta.headers['Cache-Control'])
        self.assertNotContains(self.client.get(url), acceso['clave'])

        navegador = Client()
        inicio = navegador.post(reverse('accounts:login'), {
            'identificador': acceso['usuario'], 'password': acceso['clave'],
        })
        self.assertRedirects(inicio, reverse('gastronomia:tablero_salon'), fetch_redirect_response=False)
        cambio = reverse('accounts:cambiar_password_obligatorio')
        self.assertRedirects(navegador.get(inicio.url), cambio, fetch_redirect_response=False)
        navegador.post(cambio, {'new_password1': 'Turno2026-Limon', 'new_password2': 'Turno2026-Limon'})
        self.assertEqual(navegador.get(inicio.url).status_code, 200)
        abrir = navegador.post(reverse('gastronomia:abrir_mesa_salon', args=[mesa.pk]), {'comensales': 2})
        self.assertEqual(abrir.status_code, 302)
        pedido = mesa.pedidos.get()
        self.assertEqual(pedido.mesero, mesero)
        self.assertNotEqual(navegador.get(reverse('gastronomia:cobrar_salon', args=[pedido.pk])).status_code, 200)
        permiso = self.client.post(url, {'permiso_cobro': mesero.pk, 'puede_cobrar': 'on'})
        self.assertEqual(permiso.status_code, 302)
        self.assertTrue(AccesoCobroSalon.objects.get(empresa=self.empresa, usuario=mesero).puede_cobrar)
        aviso_caja = navegador.get(reverse('gastronomia:cobrar_salon', args=[pedido.pk]))
        self.assertEqual(aviso_caja.status_code, 200)
        self.assertContains(aviso_caja, 'Abre una caja para cobrar')
        self.assertNotEqual(navegador.get(url).status_code, 200)

        restablecido = self.client.post(url, {'reiniciar': mesero.pk}).context['acceso']['clave']
        mesero.refresh_from_db()
        self.assertNotEqual(restablecido, acceso['clave'])
        self.assertTrue(mesero.check_password(restablecido))
        self.assertTrue(mesero.debe_cambiar_password)

    def test_no_restablece_meseros_de_otro_local(self):
        ajeno = CustomUser.objects.create_user('mesero-ajeno', empresa=self.otra, role=CustomUser.Roles.MESERO)
        respuesta = self.client.post(reverse('gastronomia:personal'), {'reiniciar': ajeno.pk})
        self.assertEqual(respuesta.status_code, 404)

    def test_carta_separada_de_inventario(self):
        url = reverse('gastronomia:menu')
        respuesta = self.client.post(url, {'nombre': 'AREPA DE LA CASA', 'categoria': 'Carta',
                                           'precio': '4500', 'estacion': 'cocina', 'visible': 'on'})
        self.assertRedirects(respuesta, url)
        plato = Product.objects.get(empresa=self.empresa, nombre='AREPA DE LA CASA')
        self.assertFalse(plato.inventariable)
        categoria, _ = Category.obtener_o_crear(self.empresa, 'Ingredientes')
        ingrediente = Product.objects.create(
            empresa=self.empresa, nombre='HARINA PARA AREPAS', categoria=categoria, codigo='HARINA',
        )
        ingrediente.para_empresa(self.empresa)
        inventario = self.client.get(reverse('inventory:product_list'))
        self.assertContains(inventario, ingrediente.nombre)
        self.assertNotContains(inventario, plato.nombre)
        carta = self.client.get(url)
        self.assertContains(carta, plato.nombre)
        self.assertNotContains(carta, ingrediente.nombre)

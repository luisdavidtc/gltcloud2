from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core import mail
from django.test import TestCase, override_settings
from django.urls import reverse

from clients.models import Client
from cotizaciones.models import Cotizacion, EnvioCotizacion
from inventory.models import Category, Product
from platform_admin.models import EmpresaModulo, Modulo
from tenants.models import Empresa

from .models import Sale


class PosAsistentesTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.empresa = Empresa.objects.create(nombre_comercial='POS prueba', nit='ASIST-1')
        cls.otra = Empresa.objects.create(nombre_comercial='Otra empresa', nit='ASIST-2')
        cls.usuario = get_user_model().objects.create_user(
            'pos-asistente', empresa=cls.empresa, role='admin', es_dueno=True,
        )
        for codigo in ('ventas', 'cotizaciones', 'clientes'):
            modulo, _ = Modulo.objects.get_or_create(codigo=codigo, defaults={'nombre': codigo})
            EmpresaModulo.objects.create(empresa=cls.empresa, modulo=modulo)
        cls.cliente = Client.objects.create(
            empresa=cls.empresa, documento='1234', nombre='Moisés', apellido='Saavedra',
            email='moises@example.com',
        )
        cls.cliente.compartir_con([cls.empresa])
        cls.cliente_ajeno = Client.objects.create(empresa=cls.otra, documento='2345', nombre='Otro')
        categoria = Category.objects.create(empresa=cls.empresa, nombre='Pantallas')
        cls.producto = Product.objects.create(
            empresa=cls.empresa, categoria=categoria, nombre='ONN TV', codigo='PT-0001',
            codigo_barras='012345678905',
        )
        cls.producto.compartir_con([cls.empresa])

    def setUp(self):
        self.client.force_login(self.usuario)

    def test_editar_cliente_en_pos_y_aislar_empresa(self):
        url = reverse('clients:client_update_ajax', args=[self.cliente.pk])
        datos = self.client.get(url).json()['campos']
        respuesta = self.client.post(url, {**datos, 'email': 'actualizado@example.com'}).json()
        self.assertTrue(respuesta['ok'])
        self.cliente.refresh_from_db()
        self.assertEqual(self.cliente.email, 'actualizado@example.com')
        self.assertTrue(self.cliente.disponibilidad.filter(empresa=self.empresa, activo=True).exists())
        self.assertEqual(self.client.get(reverse('clients:client_update_ajax', args=[self.cliente_ajeno.pk])).status_code, 404)

    def test_codigo_de_barras_exacto(self):
        url = reverse('sales:product_search')
        datos = self.client.get(url, {'q': '012345678905', 'exacto': '1'}).json()['resultados']
        self.assertEqual([p['id'] for p in datos], [self.producto.pk])
        self.assertEqual(datos[0]['codigo_barras'], '012345678905')
        self.assertFalse(self.client.get(url, {'q': '01234567890', 'exacto': '1'}).json()['resultados'])

    @patch('sales.pos_voz.interpretar_comando', return_value={
        'acciones': [
            {'tipo': 'agregar_producto', 'producto': 'onn tv', 'cantidad': 1, 'precio': 180000},
            {'tipo': 'asignar_cliente', 'cliente': 'Moises Saavedra'},
        ],
    })
    def test_comando_resuelve_producto_cliente_y_precio_sin_crear_venta(self, interpretar):
        url = reverse('sales:comando_pos')
        r = self.client.post(url, {'comando': 'Agrega un onn tv en 180 mil al cliente Moises Saavedra'},
                             content_type='application/json')
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()['producto_id'], self.producto.pk)
        self.assertEqual(r.json()['cliente']['id'], self.cliente.pk)
        self.assertEqual(r.json()['precio'], '180000')
        self.assertFalse(Sale.objects.exists())
        interpretar.return_value['acciones'][1]['cliente'] = 'Otro'
        self.assertEqual(self.client.post(url, {'comando': 'Agrega el mismo producto al cliente Otro'},
                                          content_type='application/json').status_code, 400)

    @patch('sales.pos_voz.interpretar_comando')
    def test_comando_resuelve_varios_productos_y_cliente_parcial(self, interpretar):
        segundo = Product.objects.create(
            empresa=self.empresa, categoria=self.producto.categoria,
            nombre='Display Honor X6', codigo='PT-0002',
        )
        segundo.compartir_con([self.empresa])
        cliente = {'tipo': 'asignar_cliente', 'cliente': 'Moisés'}
        interpretar.return_value = {'acciones': [
            {'tipo': 'agregar_producto', 'producto': 'PT-0001', 'cantidad': 1, 'precio': 180000},
            {'tipo': 'agregar_producto', 'producto': 'PT-0002', 'cantidad': 2, 'precio': None},
            cliente,
        ]}
        url = reverse('sales:comando_pos')
        r = self.client.post(url, {'comando': 'Un ONN TV a 180 mil y dos Display Honor X6 para Moisés'},
                             content_type='application/json')
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual([item['producto_id'] for item in r.json()['productos']], [self.producto.pk, segundo.pk])
        self.assertEqual(r.json()['cliente']['id'], self.cliente.pk)
        self.assertFalse(Sale.objects.exists())

        interpretar.return_value = {'acciones': [cliente]}
        r = self.client.post(url, {'comando': 'Asigna al cliente Moisés'}, content_type='application/json')
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()['productos'], [])
        self.assertEqual(r.json()['cliente']['id'], self.cliente.pk)

    @patch('sales.pos_voz.interpretar_comando')
    def test_dictado_valida_ediciones_sin_guardar_una_venta(self, interpretar):
        url = reverse('sales:comando_pos')
        for accion, campos in [
            ({'tipo': 'cambiar_precio', 'producto': 'último producto', 'precio': 150000},
             {'producto': 'último producto', 'precio': '150000'}),
            ({'tipo': 'cambiar_total', 'total': 350000}, {'total': '350000'}),
            ({'tipo': 'cambiar_cantidad', 'producto': 'Honor', 'cantidad': 2}, {'producto': 'Honor', 'cantidad': '2'}),
            ({'tipo': 'aplicar_descuento', 'descuento': 10}, {'descuento': '10'}),
            ({'tipo': 'eliminar_producto', 'producto': 'Honor'}, {'producto': 'Honor'}),
            ({'tipo': 'limpiar_carrito'}, {}),
            ({'tipo': 'cambiar_metodo_pago', 'metodo_pago': 'Nequi'}, {'metodo_pago': 'Nequi'}),
        ]:
            with self.subTest(tipo=accion['tipo']):
                interpretar.return_value = {'acciones': [accion]}
                respuesta = self.client.post(url, {'comando': 'Comando de edición'},
                                             content_type='application/json')
                self.assertEqual(respuesta.status_code, 200, respuesta.content)
                self.assertEqual(respuesta.json()['edicion'], {'tipo': accion['tipo'], **campos})
        self.assertFalse(Sale.objects.exists())

    @override_settings(EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend')
    @patch.dict('os.environ', {'COTIZACIONES_FROM_EMAIL': 'info.gltcloud@gmail.com'})
    def test_pos_guarda_cotizacion_sin_stock_y_envia_al_cliente(self):
        pe = self.producto.para_empresa(self.empresa)
        self.assertEqual(pe.stock, 0)
        r = self.client.post(reverse('sales:sale_create'), {
            'tipo_documento': 'cotizacion', 'accion_documento': 'pdf', 'cliente': self.cliente.pk,
            'producto_id': [self.producto.pk], 'cantidad': ['4'],
            'precio_unitario': ['180000'], 'descuento_item': ['0'],
        })
        self.assertEqual(r.status_code, 200, r.content)
        self.assertTrue(r.json()['correo_enviado'])
        self.assertEqual(mail.outbox[0].from_email, 'info.gltcloud@gmail.com')
        self.assertEqual(mail.outbox[0].to, ['moises@example.com'])
        self.assertEqual(mail.outbox[0].attachments[0][2], 'application/pdf')
        self.assertTrue(EnvioCotizacion.objects.get().enviado)
        self.assertEqual(Cotizacion.objects.get().detalles.get().cantidad, 4)
        pe.refresh_from_db()
        self.assertEqual(pe.stock, 0)
        self.assertFalse(Sale.objects.exists())

from django.contrib.auth import get_user_model
from django.db import connection
from django.test import TestCase, TransactionTestCase
from unittest import skipUnless
from django.urls import reverse

from inventory.models import Category, Product
from platform_admin.models import EmpresaModulo, Modulo, RegistroAuditoria
from tenants.models import Empresa

from .models import ComandaSalon, ConfiguracionSalon, EstacionPreparacion, MesaSalon, PedidoSalon, PlatoMenu, ZonaSalon


class OperacionSalonTests(TestCase):
    def setUp(self):
        self.local = Empresa.objects.create(nombre_comercial='Chapinero', nit='7788123')
        self.otra = Empresa.objects.create(nombre_comercial='Otro local', nit='7788124')
        for codigo in ('gastronomia', 'inventario', 'ventas', 'caja'):
            modulo, _ = Modulo.objects.get_or_create(codigo=codigo, defaults={'nombre': codigo})
            EmpresaModulo.objects.create(modulo=modulo, empresa=self.local)
        usuarios = get_user_model()
        self.admin = usuarios.objects.create_user('admin-salon', role='admin', empresa=self.local)
        self.mesero = usuarios.objects.create_user('mesero-salon', role='vendedor', empresa=self.local)
        self.otro_mesero = usuarios.objects.create_user('otro-mesero', role='vendedor', empresa=self.local)
        self.client.force_login(self.admin)
        self.configurar = reverse('gastronomia:configurar_salon')
        self.tablero = reverse('gastronomia:tablero_salon')
        self.zona = ZonaSalon.objects.create(empresa=self.local, nombre='Salón')
        self.mesa = MesaSalon.objects.create(zona=self.zona, nombre='Mesa 3')
        self.destino = MesaSalon.objects.create(zona=self.zona, nombre='Mesa 4')
        cat = Category.objects.create(empresa=self.local, nombre='Carta')
        self.platos = {}
        for estacion in EstacionPreparacion:
            producto = Product.objects.create(empresa=self.local, categoria=cat, nombre=estacion.label,
                                              codigo=f'MENU-{estacion.value}', inventariable=False)
            disponible = producto.para_empresa(self.local)
            disponible.precio_venta = 9000
            disponible.save(update_fields=['precio_venta'])
            self.platos[estacion] = PlatoMenu.objects.create(producto_empresa=disponible, estacion=estacion)

    def abrir(self, mesa=None):
        ConfiguracionSalon.objects.get_or_create(empresa=self.local, defaults={'activo': True})
        self.client.force_login(self.mesero)
        mesa = mesa or self.mesa
        url = reverse('gastronomia:abrir_mesa_salon', args=[mesa.pk])
        for _ in range(2):
            self.assertEqual(self.client.post(url, {'comensales': 2}).status_code, 302)
        pedido = PedidoSalon.objects.get(mesa=mesa)
        return pedido, reverse('gastronomia:cuenta_salon', args=[pedido.pk])

    def agregar(self, url, estacion):
        self.assertEqual(self.client.post(url, {
            'accion': 'agregar', 'plato': self.platos[estacion].pk, 'cantidad': 2, 'indicaciones': 'Sin azúcar',
        }).status_code, 302)

    def test_panel_abre_con_salon_activo_o_inactivo(self):
        panel = reverse('gastronomia:panel')
        self.assertContains(self.client.get(panel), reverse('gastronomia:configurar_salon'))
        self.assertNotContains(self.client.get(panel), f'href="{self.tablero}"')
        ConfiguracionSalon.objects.create(empresa=self.local, activo=True)
        respuesta = self.client.get(panel)
        self.assertContains(respuesta, f'href="{self.tablero}"')
        self.assertContains(respuesta, reverse('gastronomia:recetas'))

    def test_activacion_configuracion_y_aislamiento_local(self):
        self.assertEqual(self.client.get(self.tablero).status_code, 403)
        self.assertRedirects(self.client.post(self.configurar, {'accion': 'config', 'activo': '1'}), self.configurar)
        self.assertRedirects(self.client.post(self.configurar, {
            'accion': 'zona', 'nombre': 'Terraza', 'activa': 'on',
        }), self.configurar)
        terraza = ZonaSalon.objects.get(empresa=self.local, nombre='Terraza')
        for nombre in ('Mesa 1', 'Mesa 2'):
            self.assertRedirects(self.client.post(self.configurar, {
                'accion': 'mesa', 'zona': terraza.pk, 'nombre': nombre, 'capacidad': 4, 'activa': 'on',
            }), self.configurar)
        self.assertEqual(terraza.mesas.count(), 2)
        ajena = ZonaSalon.objects.create(empresa=self.otra, nombre='Privada')
        self.assertEqual(self.client.get(reverse('gastronomia:zona_salon', args=[ajena.pk])).status_code, 404)
        self.assertContains(self.client.get(self.tablero), self.mesa.nombre)

    def test_rondas_estaciones_precuenta_y_anulacion_autorizada(self):
        pedido, url = self.abrir()
        self.assertEqual(pedido.comensales, 2)
        self.agregar(url, EstacionPreparacion.COCINA)
        self.agregar(url, EstacionPreparacion.BAR)
        self.assertRedirects(self.client.post(url, {'accion': 'enviar'}), url)
        self.agregar(url, EstacionPreparacion.POSTRES)
        for _ in range(2):
            self.assertRedirects(self.client.post(url, {'accion': 'enviar'}), url)
        self.assertEqual(set(pedido.comandas.values_list('ronda', 'estacion')),
                         {(1, 'cocina'), (1, 'bar'), (2, 'postres')})
        linea = pedido.lineas.first()
        datos = {'accion': 'anular', 'linea': linea.pk, 'motivo': 'Pedido corregido'}
        self.assertEqual(self.client.post(url, datos).status_code, 403)
        self.client.force_login(self.admin)
        self.assertRedirects(self.client.post(url, datos), url)
        linea.refresh_from_db()
        self.assertIsNotNone(linea.anulada)
        ticket = reverse('gastronomia:ticket_salon', args=[linea.comanda_id])
        self.assertContains(self.client.get(ticket), 'Pedido corregido')
        self.assertContains(self.client.get(reverse('gastronomia:comandas_salon', args=['cocina'])), 'Anulada')
        self.assertRedirects(self.client.post(url, {'accion': 'precuenta'}),
                             reverse('gastronomia:precuenta_salon', args=[pedido.pk]))
        pedido.refresh_from_db()
        self.assertEqual(pedido.estado, PedidoSalon.Estado.CUENTA)
        self.assertTrue(RegistroAuditoria.objects.filter(accion='Anuló línea de la cuenta').exists())

    def test_separar_mover_y_unir_cuentas(self):
        pedido, url = self.abrir()
        self.agregar(url, EstacionPreparacion.COCINA)
        self.agregar(url, EstacionPreparacion.BAR)
        self.client.force_login(self.admin)
        separada = pedido.lineas.last()
        self.assertRedirects(self.client.post(url, {
            'accion': 'cambiar', 'tipo_cambio': 'separar', 'mesa': self.destino.pk, 'lineas': [separada.pk],
        }), url)
        otro = PedidoSalon.objects.get(mesa=self.destino)
        self.assertEqual(otro.lineas.get(), separada)
        libre = MesaSalon.objects.create(zona=self.zona, nombre='Mesa 5')
        self.assertRedirects(self.client.post(url, {
            'accion': 'cambiar', 'tipo_cambio': 'mover', 'mesa': libre.pk,
        }), url)
        pedido.refresh_from_db()
        self.assertEqual(pedido.mesa, libre)
        self.assertRedirects(self.client.post(url, {
            'accion': 'cambiar', 'tipo_cambio': 'unir', 'mesa': self.destino.pk,
        }), reverse('gastronomia:cuenta_salon', args=[otro.pk]))
        self.assertEqual(otro.lineas.count(), 2)
        pedido.refresh_from_db()
        self.assertEqual(pedido.estado, PedidoSalon.Estado.UNIDO)

    def test_otro_mesero_no_puede_editar_cuenta(self):
        pedido, url = self.abrir()
        self.client.force_login(self.otro_mesero)
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertEqual(self.client.post(url, {'accion': 'enviar'}).status_code, 404)
        self.assertFalse(ComandaSalon.objects.filter(pedido=pedido).exists())

    def test_cobro_por_platos_pasando_por_pos_y_caja_sin_duplicados(self):
        from cashregister.denominations import DENOMINACIONES
        from cashregister.models import CajaConfigurada, CashMovement, CashSession
        from company.models import Company
        from sales.models import Sale
        from clients.models import Client
        from urllib.parse import parse_qs, urlparse
        from .models import AccesoCobroSalon

        pedido, cuenta_url = self.abrir()
        self.agregar(cuenta_url, EstacionPreparacion.COCINA)
        self.agregar(cuenta_url, EstacionPreparacion.BAR)
        pedido.refresh_from_db()
        self.mesero.role = 'mesero'
        self.mesero.save(update_fields=['role'])
        AccesoCobroSalon.objects.create(empresa=self.local, usuario=self.mesero, puede_cobrar=True)
        empresa_config = Company.para_empresa(self.local)
        efectivo = empresa_config.metodos_pago.create(nombre='Efectivo', codigo='efectivo', afecta_caja=True)
        tarjeta = empresa_config.metodos_pago.create(nombre='Tarjeta', codigo='tarjeta', afecta_caja=False)
        caja_configurada = CajaConfigurada.objects.create(
            empresa=self.local, nombre='Caja salón', responsable=self.admin,
        )
        caja_configurada.metodos.add(efectivo, tarjeta)
        caja_configurada.operadores.add(self.mesero)
        caja = CashSession.objects.create(
            empresa=self.local, usuario=self.admin, caja=caja_configurada, saldo_inicial=0,
            apertura_denominaciones={str(denominacion): 0 for denominacion in DENOMINACIONES},
        )
        cobro = reverse('gastronomia:cobrar_salon', args=[pedido.pk])
        self.assertContains(self.client.get(cobro), 'Hay platos sin enviar a cocina')
        inicio = self.client.get(cobro + '?sin_enviar=1')
        self.assertEqual(inicio.status_code, 302)
        pos_url = inicio.url
        pos = self.client.get(pos_url)
        self.assertEqual(pos.status_code, 200)
        self.assertContains(pos, 'Mesa 3 · Cuenta #')
        self.assertContains(pos, 'id="posCuentaLineas"')
        self.assertEqual(PedidoSalon.objects.get(pk=pedido.pk).cobro_usuario_id, self.mesero.pk)
        repetida = self.client.get(cobro + '?sin_enviar=1')
        self.assertEqual(repetida.status_code, 302)
        self.assertTrue(RegistroAuditoria.objects.filter(accion='Abrió cobro de cuenta en POS').exists())
        self.assertEqual(self.client.post(cuenta_url, {
            'accion': 'agregar', 'plato': self.platos[EstacionPreparacion.COCINA].pk,
            'cantidad': 1, 'indicaciones': '',
        }).status_code, 403)
        token = parse_qs(urlparse(pos_url).query)['token'][0]
        self.client.get(cobro + f'?liberar=1&token={token}')
        pedido.refresh_from_db()
        self.assertIsNone(pedido.cobro_usuario_id)
        inicio = self.client.get(cobro + '?sin_enviar=1')
        pos_url = inicio.url
        self.assertEqual(self.client.get(pos_url).status_code, 200)

        lineas = list(pedido.lineas.order_by('pk'))
        cliente, _ = Client.objects.get_or_create(
            empresa=self.local, documento='CF-000000', defaults={'nombre': 'Cliente', 'apellido': 'Mostrador'},
        )
        datos = {
            'origen': 'pos', 'cuenta_salon_id': pedido.pk, 'cuenta_salon_token': parse_qs(urlparse(pos_url).query)['token'][0],
            'cliente': cliente.pk,
            'descuento_porcentaje': '0', 'observaciones': 'Cuenta salón',
            'sesion_caja_pos': caja.pk,
            'producto_id': [str(linea.plato.producto_empresa.producto_id) for linea in lineas],
            'cantidad': [str(linea.cantidad) for linea in lineas],
            'precio_unitario': [str(linea.precio) for linea in lineas],
            'tipo_precio': ['personalizado'] * len(lineas),
            'descuento_item': ['0'] * len(lineas),
            'pago_metodo': [efectivo.pk, tarjeta.pk], 'pago_valor': ['18000', '18000'],
        }
        respuesta = self.client.post(pos_url, datos)
        if respuesta.status_code == 200:
            self.fail(f"Errores POS: {respuesta.context[-1]['form'].errors}; mensajes={list(respuesta.context['messages'])}")
        self.assertEqual(respuesta.status_code, 302)
        venta = Sale.objects.get(empresa=self.local)
        self.assertEqual(venta.items.count(), 2)
        self.assertEqual(venta.pagos.count(), 2)
        self.assertEqual(CashMovement.objects.get(sesion=caja).valor, 18000)
        self.assertEqual(pedido.lineas.filter(venta=venta).count(), 2)
        pedido.refresh_from_db()
        self.mesa.refresh_from_db()
        self.assertEqual(pedido.estado, PedidoSalon.Estado.CERRADO)
        self.assertIsNone(pedido.cobro_usuario_id)
        self.assertTrue(self.mesa.por_limpiar)
        self.assertEqual(self.client.post(pos_url, datos).status_code, 302)
        self.assertEqual(Sale.objects.filter(empresa=self.local).count(), 1)
        self.assertEqual(self.client.get(reverse('gastronomia:comprobante_cobro', args=[pedido.pk])).status_code, 200)

    def test_mesero_sin_permiso_no_ve_cobrar_ni_accede_al_pos_de_cuenta(self):
        pedido, cuenta_url = self.abrir()
        self.agregar(cuenta_url, EstacionPreparacion.COCINA)
        self.mesero.role = 'mesero'
        self.mesero.save(update_fields=['role'])
        self.client.force_login(self.mesero)
        self.assertNotContains(self.client.get(cuenta_url), 'Cobrar')
        self.assertEqual(self.client.get(reverse('gastronomia:cobrar_salon', args=[pedido.pk])).status_code, 403)
        self.assertEqual(self.client.get(reverse('sales:sale_create') + f'?cuenta_salon={pedido.pk}').status_code, 403)


@skipUnless(connection.vendor == 'postgresql', 'El caso concurrente requiere bloqueos PostgreSQL.')
class CobroSalonConcurrenteTests(TransactionTestCase):
    def test_dos_cobros_simultaneos_crean_una_sola_venta(self):
        from concurrent.futures import ThreadPoolExecutor
        from datetime import datetime, timezone
        from threading import Barrier
        from unittest.mock import patch

        from cashregister.denominations import DENOMINACIONES
        from cashregister.models import CashMovement, CashSession
        from company.models import Company
        from django.db import close_old_connections
        from django.test import Client
        from sales.models import Sale

        OperacionSalonTests.setUp(self)
        with patch('django.utils.timezone.now', return_value=datetime(2026, 7, 14, 15, tzinfo=timezone.utc)):
            pedido, url = OperacionSalonTests.abrir(self)
            OperacionSalonTests.agregar(self, url, EstacionPreparacion.COCINA)
            self.client.post(url, {'accion': 'enviar'})
            caja = CashSession.objects.create(
                empresa=self.local, usuario=self.mesero, saldo_inicial=0,
                apertura_denominaciones={str(denominacion): 0 for denominacion in DENOMINACIONES},
            )
            metodo = Company.para_empresa(self.local).metodos_pago.create(
                nombre='Efectivo', codigo='efectivo', afecta_caja=True,
            )
            cobrar = reverse('gastronomia:cobrar_salon', args=[pedido.pk])
            linea = pedido.lineas.get()
            barrera = Barrier(2, timeout=15)

            def cobrar_en_pestaña():
                close_old_connections()
                try:
                    cliente = Client()
                    cliente.force_login(self.mesero)
                    barrera.wait()
                    return cliente.post(cobrar, {
                        'lineas': [linea.pk], 'metodo_1': metodo.pk, 'valor_1': 18000,
                    }).status_code
                finally:
                    close_old_connections()

            with ThreadPoolExecutor(max_workers=2) as ejecutor:
                tareas = [ejecutor.submit(cobrar_en_pestaña) for _ in range(2)]
                self.assertEqual([tarea.result(timeout=25) for tarea in tareas], [302, 302])
            self.assertEqual(Sale.objects.filter(empresa=self.local).count(), 1)
            self.assertEqual(CashMovement.objects.get(sesion=caja).valor, 18000)
            pedido.refresh_from_db()
            self.assertEqual(pedido.estado, PedidoSalon.Estado.CERRADO)

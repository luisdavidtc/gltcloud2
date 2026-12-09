from django.test import Client
from django.urls import reverse

from clients.models import Client as Tercero
from platform_admin.models import EmpresaModulo, Modulo
from repairs.models import RepairOrder
from sales.models import Sale

from .guias_models import GuiaEnvio
from .models import PedidoOnline
from .tests import TiendaBase
from .tests_domicilios_fase2 import Fase2Base


class GuiaPropiaTests(Fase2Base):
    def test_asignar_y_reasignar_conserva_guia_propia_y_externa(self):
        pedido = self.listo('guia-propia', cliente_documento='10101010')
        externa = GuiaEnvio.objects.create(pedido=pedido, datos={'numero': 'EXT-123', 'transportadora': 'Envíos locales'})
        self.asignar(pedido)
        propia = pedido.guias_envio.get(interna=True)
        self.assertRegex(propia.numero, r'^[0-9]{12}$')
        self.asignar(pedido, self.d2)
        self.assertEqual(pedido.guias_envio.get(interna=True).numero, propia.numero)
        self.assertEqual(pedido.guias_envio.count(), 2)
        self.assertEqual(pedido.eventos.filter(nota__startswith='Guía interna generada').count(), 1)
        self.entrar(self.admin_a, self.a)
        detalle = reverse('tienda:pedido_detalle', args=[pedido.pk])
        self.assertContains(self.client.get(detalle), f'codigo={propia.numero}')
        etiqueta = self.client.get(reverse('tienda:guia_imprimir', args=[pedido.pk]))
        for marca in ('size: 100mm 150mm', propia.numero, 'Código de barras Code128', 'Calle 10', 'DATOS DEL PAQUETE'):
            self.assertContains(etiqueta, marca)
        self.assertNotContains(etiqueta, externa.numero)
        imprimir_externa = reverse('tienda:guia_imprimir_individual', args=[pedido.pk, externa.pk])
        self.assertContains(self.client.get(imprimir_externa), externa.numero)
        self.entrar(self.admin_b, self.b)
        self.assertEqual(self.client.get(imprimir_externa).status_code, 404)


class ConsultaVerificadaTests(TiendaBase):
    def test_guia_externa_y_comprobante_de_impresion_con_verificacion(self):
        pedido = PedidoOnline.objects.create(
            empresa=self.a, numero=1, cliente_nombre='Dato reservado', cliente_documento='12345678',
            cliente_telefono='3001234567', ciudad_entrega='Bogotá', total=100000,
        )
        guia = GuiaEnvio.objects.create(pedido=pedido, datos={'numero': 'ext-ABC', 'recibe_direccion': 'Dirección privada',
                                                               'transportadora': 'Transporte de muestra'})
        cliente = Client()
        url = reverse('tienda_publica:consulta', args=[self.a.slug])
        publica = cliente.get(url, {'codigo': guia.numero})
        self.assertContains(publica, guia.numero)
        self.assertNotContains(publica, 'Transporte de muestra')
        self.assertContains(cliente.post(url, {'tipo': 'guia', 'codigo': guia.numero, 'verificacion': '4567'}), 'No encontramos')
        valida = cliente.post(url, {'tipo': 'guia', 'codigo': guia.numero, 'verificacion': '+573001234567'})
        self.assertContains(valida, 'Transporte de muestra')
        self.assertNotContains(valida, 'Dirección privada')
        self.assertNotContains(valida, 'Dato reservado')
        self.assertIn('no-store', valida['Cache-Control'])
        token = valida.context['comprobante']
        argumentos = {'accion': 'imprimir', 'comprobante': token}
        self.assertEqual(Client().post(url, argumentos).status_code, 404)
        self.assertContains(cliente.post(url, argumentos), 'Imprimir o guardar PDF')
        otra = reverse('tienda_publica:consulta', args=[self.b.slug])
        self.assertEqual(cliente.post(otra, argumentos).status_code, 404)

    def test_limite_por_pedido_aplica_tambien_a_su_codigo_de_guia(self):
        pedido = PedidoOnline.objects.create(
            empresa=self.a, numero=1, cliente_nombre='Cliente', cliente_documento='12345678',
            cliente_telefono='3001234567', total=100000,
        )
        guia = GuiaEnvio.objects.create(pedido=pedido, datos={'numero': 'EXT-123'})
        cliente = Client()
        url = reverse('tienda_publica:consulta', args=[self.a.slug])
        for _ in range(12):
            cliente.post(url, {'tipo': 'guia', 'codigo': pedido.numero_display, 'verificacion': '99999999'})
        respuesta = cliente.post(url, {'tipo': 'guia', 'codigo': guia.numero, 'verificacion': '12345678'})
        self.assertContains(respuesta, 'No encontramos')
        self.assertNotContains(respuesta, 'Imprimir o guardar PDF')

    def test_factura_y_servicio_por_empresa_y_sin_notas_internas(self):
        tercero = Tercero.objects.create(empresa=self.a, nombre='Compradora', documento='12345678')
        venta = Sale(empresa=self.a, cliente=tercero, vendedor=self.admin_a, invoice_number=607,
                     total=30000, estado=Sale.Estado.COMPLETADA, observaciones='Nota privada de venta')
        Sale.objects.bulk_create([venta])
        orden = RepairOrder.objects.create(empresa=self.a, cliente=tercero,
                                           equipo='Portátil', concepto_servicio='Revisión',
                                           patron_acceso='No mostrar este patrón', falla_reportada='Equipo lento')
        orden.intervenciones.create(estado_nuevo='diagnostico', nota='Nota privada del técnico')
        url = reverse('tienda_publica:consulta', args=[self.a.slug])
        cliente = Client()
        factura = cliente.post(url, {'tipo': 'auto', 'codigo': '000607', 'verificacion': '12.345.678'})
        self.assertContains(factura, '000607')
        self.assertNotContains(factura, 'Nota privada de venta')

        modulo, _ = Modulo.objects.get_or_create(codigo='reparaciones', defaults={'nombre': 'Servicio técnico'})
        EmpresaModulo.objects.update_or_create(empresa=self.a, modulo=modulo, defaults={'activo': True})
        respuesta = cliente.post(url, {'tipo': 'servicio', 'codigo': orden.numero_orden, 'verificacion': '12345678'})
        self.assertContains(respuesta, 'Portátil')
        self.assertContains(respuesta, 'En diagnóstico')
        self.assertNotContains(respuesta, 'No mostrar este patrón')
        self.assertNotContains(respuesta, 'Nota privada del técnico')

    def test_portal_general_por_host_y_factura_interna(self):
        tercero = Tercero.objects.create(empresa=self.a, nombre='Cliente', documento='12345678')
        venta = Sale(empresa=self.a, cliente=tercero, vendedor=self.admin_a, invoice_number=608,
                     total=40000, estado=Sale.Estado.COMPLETADA)
        Sale.objects.bulk_create([venta])
        cliente = Client(HTTP_HOST='consultaglt.filtrosafar.com')
        self.assertContains(cliente.get('/'), 'Consulta GLT')
        self.assertEqual(cliente.get('/admin/').status_code, 404)
        self.assertContains(cliente.post('/', {'tipo': 'auto', 'codigo': venta.numero, 'verificacion': 'incorrecto'}), 'No encontramos')
        coincidencia = cliente.post('/', {'tipo': 'auto', 'codigo': venta.numero, 'verificacion': '12345678'})
        self.assertContains(coincidencia, 'Facturación y comprobante')
        self.assertContains(cliente.post('/', {
            'accion': 'imprimir', 'comprobante': coincidencia.context['comprobante'],
        }), 'Imprimir o guardar PDF')

    def test_portal_general_guia_aleatoria_sin_indicar_tienda(self):
        from .guias_servicio import generar_interna

        pedido = PedidoOnline.objects.create(
            empresa=self.a, numero=1, cliente_nombre='Cliente', cliente_documento='12345678',
            tipo_entrega=PedidoOnline.Entrega.ENVIO, ciudad_entrega='Manizales', total=100000,
        )
        guia = generar_interna(pedido, self.admin_a)
        self.assertRegex(guia.numero, r'^[1-9][0-9]{11}$')
        consulta = Client().post(reverse('consulta_general'), {
            'tipo': 'auto', 'codigo': guia.numero, 'verificacion': '12345678',
        })
        self.assertContains(consulta, 'Manizales')
        self.assertContains(consulta, guia.numero)

"""Pruebas de la facturación de reparaciones (RepairOrder.facturar).

Ejecutar con: python manage.py test repairs
"""
from decimal import Decimal

from django.test import Client as BrowserClient, TestCase

from accounts.models import CustomUser
from cashregister.denominations import DENOMINACIONES
from cashregister.models import CashSession
from clients.models import Client
from inventory.models import Category, Product, ProductoEmpresa, TipoIVA
from platform_admin.models import EmpresaModulo, Modulo
from tenants.models import Empresa

from .models import RepairOrder, RepairPart


class FacturarReparacionTests(TestCase):
    def setUp(self):
        self.empresa = Empresa.objects.create(nombre_comercial='Taller', nit='900', estado='activa')
        self.usuario = CustomUser.objects.create_user(
            username='admin_taller', password='clave', empresa=self.empresa, role='admin',
        )
        modulo, _ = Modulo.objects.get_or_create(codigo='caja', defaults={'nombre': 'Caja'})
        EmpresaModulo.objects.update_or_create(empresa=self.empresa, modulo=modulo, defaults={'activo': True})
        CashSession.objects.create(
            empresa=self.empresa, usuario=self.usuario, saldo_inicial=0,
            apertura_denominaciones={str(d): 0 for d in DENOMINACIONES},
        )
        self.cliente = Client.objects.create(empresa=self.empresa, nombre='Ana', documento='111')

        cat = Category.objects.create(empresa=self.empresa, nombre='Repuestos')
        self.pantalla = Product.objects.create(
            empresa=self.empresa, categoria=cat, codigo='PANT-1', nombre='Pantalla OLED',
            precio_compra=Decimal('150000'), precio_venta=Decimal('250000'), stock=5,
        )
        self.pe = ProductoEmpresa.objects.create(
            producto=self.pantalla, empresa=self.empresa, stock=5,
            precio_compra=Decimal('150000'), precio_venta=Decimal('250000'),
        )

    def orden(self, mano_obra=0, partes=()):
        orden = RepairOrder.objects.create(
            empresa=self.empresa, cliente=self.cliente, equipo='Celular',
            falla_reportada='No enciende', mano_obra=Decimal(mano_obra),
        )
        for producto, desc, cant, precio in partes:
            RepairPart.objects.create(
                orden=orden, producto=producto, descripcion=desc,
                cantidad=cant, precio_unitario=Decimal(precio),
            )
        orden.recalcular()
        return orden

    def lineas(self, venta):
        return [
            (i.producto.nombre, i.cantidad, i.precio_unitario, i.subtotal)
            for i in venta.items.select_related('producto').order_by('pk')
        ]

    def test_cada_repuesto_es_un_concepto_individual_sin_mano_de_obra(self):
        orden = self.orden(partes=[
            (self.pantalla, 'Pantalla OLED', 2, '250000'),
            (None, 'Batería genérica', 3, '40000'),
            (None, 'Flex de carga', 1, '25000'),
        ])
        venta = orden.facturar(self.usuario)

        self.assertEqual(self.lineas(venta), [
            ('Pantalla OLED', 2, Decimal('250000'), Decimal('500000.00')),
            ('Batería genérica', 3, Decimal('40000'), Decimal('120000.00')),
            ('Flex de carga', 1, Decimal('25000'), Decimal('25000.00')),
        ])
        nombres = ' '.join(n for n, *_ in self.lineas(venta)).lower()
        self.assertNotIn('servicio técnico', nombres)
        self.assertNotIn('mano de obra', nombres)
        self.assertEqual(venta.total, Decimal('645000.00'))

    def test_mano_de_obra_solo_si_se_agrego(self):
        orden = self.orden(mano_obra='30000', partes=[(None, 'Flex de carga', 1, '25000')])
        venta = orden.facturar(self.usuario)
        self.assertEqual(self.lineas(venta), [
            ('Mano de obra técnica', 1, Decimal('30000.00'), Decimal('30000.00')),
            ('Flex de carga', 1, Decimal('25000'), Decimal('25000.00')),
        ])
        self.assertEqual(venta.total, Decimal('55000.00'))

    def test_no_duplica_registros_ni_toca_inventario(self):
        o1 = self.orden(partes=[(self.pantalla, 'Pantalla OLED', 1, '250000'), (None, 'Flex de carga', 1, '25000')])
        v1 = o1.facturar(self.usuario)
        conceptos = Product.objects.filter(empresa=self.empresa, codigo__startswith='SERV-').count()

        o2 = self.orden(partes=[(None, 'Flex de carga', 2, '25000')])
        o2.facturar(self.usuario)
        self.assertEqual(Product.objects.filter(empresa=self.empresa, codigo__startswith='SERV-').count(), conceptos)

        # Reintento de facturar la misma orden: no crea otra venta.
        with self.assertRaises(ValueError):
            o1.facturar(self.usuario)
        self.assertEqual(v1.items.count(), 2)

        # Facturar no descuenta stock (ya se descontó al agregar el repuesto).
        self.pe.refresh_from_db()
        self.pantalla.refresh_from_db()
        self.assertEqual(self.pe.stock, 5)
        self.assertEqual(self.pantalla.stock, 5)

    def test_descuento_global_se_conserva(self):
        orden = self.orden(partes=[(None, 'Flex de carga', 2, '25000')])
        venta = orden.facturar(self.usuario)
        venta.descuento_porcentaje = Decimal('10')
        venta.recalcular()
        self.assertEqual(venta.subtotal, Decimal('50000.00'))
        self.assertEqual(venta.descuento_valor, Decimal('5000.00'))
        self.assertEqual(venta.total, Decimal('45000.00'))

class OrdenPosTests(TestCase):
    def setUp(self):
        from clients.models import ClienteEmpresa

        self.empresa = Empresa.objects.create(nombre_comercial='Recepción GLT', nit='901', estado='activa')
        self.usuario = CustomUser.objects.create_user(
            username='recepcion', password='clave', empresa=self.empresa, role='admin',
        )
        modulo, _ = Modulo.objects.get_or_create(codigo='reparaciones', defaults={'nombre': 'Servicio Técnico'})
        EmpresaModulo.objects.create(empresa=self.empresa, modulo=modulo, activo=True)
        self.cliente = Client.objects.create(empresa=self.empresa, nombre='Ana', documento='222', celular='3005551234')
        ClienteEmpresa.objects.get_or_create(empresa=self.empresa, cliente=self.cliente)
        categoria = Category.objects.create(empresa=self.empresa, nombre='Pantallas')
        self.producto = Product.objects.create(empresa=self.empresa, categoria=categoria, codigo='P1', nombre='Pantalla')
        self.stock, _ = ProductoEmpresa.objects.update_or_create(
            empresa=self.empresa, producto=self.producto, defaults={'stock': 3, 'precio_venta': 50000, 'activo': True},
        )

    def test_recepcion_pos_conserva_stock_totales_y_acciones(self):
        from django.urls import reverse

        self.client.force_login(self.usuario)
        url = reverse('repairs:order_create')
        form = self.client.get(url)
        self.assertContains(form, 'Tipo de equipo')
        self.assertContains(form, 'ELECTRODOMESTICO')
        self.assertContains(form, 'id="productoResultados"')
        self.assertContains(form, 'name="tipo_iva_mano_obra"')
        self.assertNotContains(form, 'name="tipo_iva_estimado"')
        respuesta = self.client.post(url, {
            'cliente': self.cliente.pk, 'equipo': 'CELULAR', 'marca': 'Motorola',
            'patron_acceso': 'abc', 'falla_reportada': 'no carga', 'diagnostico': 'revisar conector',
            'mano_obra': 1000, 'tipo_iva_mano_obra': 'excluido', 'costo_estimado': 70000,
            'fecha_entrega_prevista': '2026-12-01', 'hora_entrega_prevista': '14:30',
            'parte_producto_id': self.producto.pk, 'parte_descripcion': 'Pantalla',
            'parte_cantidad': 1, 'parte_precio': 50000,
        }, follow=True)
        orden = RepairOrder.objects.get(empresa=self.empresa)
        self.stock.refresh_from_db()
        self.assertEqual(self.stock.stock, 2)
        self.assertEqual(orden.total, Decimal('51000'))
        self.assertEqual(orden.costo_estimado, Decimal('70000'))
        self.assertEqual(str(orden.fecha_entrega_prevista), '2026-12-01')
        self.assertEqual(orden.hora_entrega_prevista.strftime('%H:%M'), '14:30')
        self.assertIsNone(orden.fecha_entrega)
        self.assertEqual((orden.marca, orden.patron_acceso, orden.diagnostico), ('MOTOROLA', 'ABC', 'REVISAR CONECTOR'))
        for texto in ('ordenCreada', 'formato=ticket', 'formato=carta', 'wa.me/573005551234', 'agenda=1'):
            self.assertContains(respuesta, texto)
        agenda = self.client.get(reverse('repairs:order_list'), {'agenda': '1'})
        self.assertContains(agenda, orden.numero_orden)
        self.assertContains(agenda, '14:30')
        self.assertContains(self.client.get(orden.get_public_status_url()), '14:30')

    def test_reparacion_con_solo_mano_de_obra(self):
        from django.urls import reverse

        self.client.force_login(self.usuario)
        url = reverse('repairs:order_create')
        datos = {
            'cliente': self.cliente.pk, 'equipo': 'CELULAR', 'falla_reportada': 'No carga',
            'mano_obra': '55000', 'tipo_iva_mano_obra': 'exento', 'costo_estimado': '60000',
            'fecha_entrega_prevista': '2026-12-01',
        }
        incompleta = self.client.post(url, datos)
        self.assertContains(incompleta, 'Indica la hora de entrega.')
        self.assertFalse(RepairOrder.objects.filter(empresa=self.empresa).exists())
        respuesta = self.client.post(url, {**datos, 'hora_entrega_prevista': '09:15'})
        self.assertEqual(respuesta.status_code, 302)
        orden = RepairOrder.objects.get(empresa=self.empresa)
        self.assertEqual(orden.total, Decimal('55000'))
        self.assertEqual(orden.iva_valor, 0)
        self.assertEqual(orden.tipo_iva_mano_obra, TipoIVA.EXENTO)
        self.assertEqual(orden.costo_estimado, Decimal('60000'))
        self.assertFalse(orden.repuestos.exists())
        self.stock.refresh_from_db()
        self.assertEqual(self.stock.stock, 3)

    def test_iva_incluido_por_producto_y_mano_de_obra_coincide_con_factura(self):
        from django.urls import reverse

        Product.objects.filter(pk=self.producto.pk).update(
            tipo_iva_venta=TipoIVA.GRAVADO, impuesto_venta_porcentaje=19,
        )
        otra_categoria = self.producto.categoria
        cable = Product.objects.create(
            empresa=self.empresa, categoria=otra_categoria, codigo='P2', nombre='Cable',
            tipo_iva_venta=TipoIVA.EXENTO, impuesto_venta_porcentaje=0,
        )
        ProductoEmpresa.objects.update_or_create(
            empresa=self.empresa, producto=cable, defaults={'stock': 2, 'activo': True},
        )
        modulo, _ = Modulo.objects.get_or_create(codigo='caja', defaults={'nombre': 'Caja'})
        EmpresaModulo.objects.create(empresa=self.empresa, modulo=modulo, activo=True)
        CashSession.objects.create(
            empresa=self.empresa, usuario=self.usuario, saldo_inicial=0,
            apertura_denominaciones={str(d): 0 for d in DENOMINACIONES},
        )
        self.client.force_login(self.usuario)
        respuesta = self.client.post(reverse('repairs:order_create'), {
            'cliente': self.cliente.pk, 'equipo': 'CELULAR', 'falla_reportada': 'No carga',
            'mano_obra': '11900', 'costo_estimado': '23800',
            'parte_producto_id': [self.producto.pk, cable.pk], 'parte_descripcion': ['Pantalla', 'Cable'],
            'parte_cantidad': [1, 1], 'parte_precio': ['75000', '2500'],
        })
        self.assertEqual(respuesta.status_code, 302)
        orden = RepairOrder.objects.get(empresa=self.empresa)
        self.assertEqual(orden.total, Decimal('89400'))
        self.assertEqual(orden.iva_valor, Decimal('13874.79'))
        self.assertEqual(orden.iva_estimado, Decimal('3800'))
        Product.objects.filter(pk=self.producto.pk).update(impuesto_venta_porcentaje=5)
        venta = orden.facturar(self.usuario)
        self.assertEqual(venta.total, orden.total)
        self.assertEqual(venta.iva_valor, orden.iva_valor)

    def test_foto_referencia_resuelve_marca_modelo_en_inventario_activo(self):
        from django.urls import reverse

        Product.objects.filter(pk=self.producto.pk).update(marca='Redmi', modelo='Note 13', imagen='productos/note13.png')
        self.client.force_login(self.usuario)
        url = reverse('repairs:equipo_foto_referencia')
        datos = {'marca': 'REDMI', 'modelo': 'note 13'}
        self.assertTrue(self.client.get(url, datos).json()['imagen'].endswith('/productos/note13.png'))
        ProductoEmpresa.objects.filter(pk=self.stock.pk).update(activo=False)
        self.assertIsNone(self.client.get(url, datos).json()['imagen'])


    def test_consulta_publica_guarda_solo_una_firma_valida(self):
        import base64
        from io import BytesIO

        from django.urls import reverse
        from PIL import Image, ImageDraw

        orden = RepairOrder.objects.create(
            empresa=self.empresa, cliente=self.cliente, equipo='TABLET', falla_reportada='Pantalla',
            patron_acceso='CLAVE_PRIVADA',
        )
        self.client.force_login(self.usuario)
        listado = reverse('repairs:order_list')
        self.assertContains(self.client.get(listado), 'Pendiente de firma')
        url = orden.get_public_status_url()
        navegador = BrowserClient(enforce_csrf_checks=True)
        pagina = navegador.get(url)
        self.assertNotContains(pagina, orden.patron_acceso)
        self.assertEqual(pagina['Referrer-Policy'], 'same-origin')
        datos = {
            'firma_nombre': 'Ana', 'acepta_firma': 'on', 'firma': 'inválida',
            'csrfmiddlewaretoken': str(pagina.context['csrf_token']),
        }
        self.assertEqual(navegador.post(url, datos, HTTP_ORIGIN='null').status_code, 403)
        origen = 'http://testserver'
        self.assertContains(
            navegador.post(url, datos, HTTP_ORIGIN=origen),
            'Dibuja una firma válida', status_code=400,
        )
        imagen = Image.new('RGB', (160, 80), 'white')
        ImageDraw.Draw(imagen).line((10, 40, 120, 20), fill='black', width=3)
        png = BytesIO()
        imagen.save(png, format='PNG')
        datos['firma'] = 'data:image/png;base64,' + base64.b64encode(png.getvalue()).decode('ascii')
        self.assertContains(navegador.post(url, datos, follow=True, HTTP_ORIGIN=origen), 'Firma registrada')
        navegador.post(url, {**datos, 'firma_nombre': 'Otra persona'}, HTTP_ORIGIN=origen)
        orden.refresh_from_db()
        self.assertEqual(orden.firma_nombre, 'Ana')
        self.assertTrue(orden.firma_cliente)
        self.assertIsNotNone(orden.firma_fecha)
        respuesta = self.client.get(listado)
        self.assertContains(respuesta, 'Firma autorizada')
        self.assertNotContains(respuesta, 'Pendiente de firma')

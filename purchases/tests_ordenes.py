"""
Órdenes de compra + Recepción de mercancía: flujo completo, inventario/Kardex
sin duplicados, factura de compra (contado y crédito), permisos y aislamiento
multiempresa.  Ejecutar:  python manage.py test purchases.tests_ordenes
"""

from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from company import tesoreria
from company.models import Company, MovimientoMetodoPago
from inventory.models import Category, MovimientoInventario, Product, ProductoEmpresa
from platform_admin.models import EmpresaModulo, Modulo
from providers.models import Proveedor
from purchases import ordenes as svc
from purchases.models import (
    Compra, ConsecutivoCompras, CuentaPorPagar, ItemOrdenCompra, OrdenCompra, RecepcionMercancia,
)
from tenants.models import Empresa

User = get_user_model()
M = MovimientoMetodoPago


def _empresa(nombre, nit):
    e = Empresa.objects.create(nombre_comercial=nombre, nit=nit, estado='activa')
    for codigo in ('compras', 'inventario', 'caja'):
        modulo, _ = Modulo.objects.get_or_create(codigo=codigo, defaults={'nombre': codigo.title()})
        EmpresaModulo.objects.update_or_create(empresa=e, modulo=modulo, defaults={'activo': True})
    return e


class Base(TestCase):
    def setUp(self):
        self.empresa = _empresa('Tienda', '900400000-1')
        self.admin = User.objects.create_user(
            username='admin', password='x', role='admin', empresa=self.empresa, email='a@x.com')
        self.company = Company.para_empresa(self.empresa)
        tesoreria.asegurar_metodos_tesoreria(self.company)
        cat = Category.objects.create(empresa=self.empresa, nombre='General')
        self.p1 = Product.objects.create(
            empresa=self.empresa, codigo='P1', nombre='Mouse', categoria=cat, precio_compra=1000, precio_venta=2000)
        self.p2 = Product.objects.create(
            empresa=self.empresa, codigo='P2', nombre='Teclado', categoria=cat, precio_compra=3000, precio_venta=5000)
        for p in (self.p1, self.p2):
            ProductoEmpresa.objects.create(producto=p, empresa=self.empresa, stock=0)
        self.proveedor = Proveedor.objects.create(
            empresa=self.empresa, razon_social='Prov SA', nit='800333444-1', condicion_pago_dias=30)

    def stock(self, producto):
        return ProductoEmpresa.objects.get(producto=producto, empresa=self.empresa).stock

    def nueva_orden(self, aprobar=True, iva='0', descuento_pct='0'):
        orden = OrdenCompra(
            empresa=self.empresa, proveedor=self.proveedor,
            iva_porcentaje=Decimal(iva), descuento_porcentaje=Decimal(descuento_pct),
        )
        svc.guardar_orden(orden, [
            {'producto': self.p1, 'cantidad': 10, 'costo': Decimal('1000'), 'descuento': Decimal('0')},
            {'producto': self.p2, 'cantidad': 5, 'costo': Decimal('3000'), 'descuento': Decimal('500')},
        ], self.admin)
        if aprobar:
            svc.enviar_a_aprobacion(orden, self.admin)
            svc.aprobar_orden(orden, self.admin)
        return orden

    def recepcion(self, orden, cantidades, danadas=None, devueltas=None, confirmar=True):
        """cantidades: lista de recibidas por línea de la orden (en orden)."""
        danadas = danadas or [0] * len(cantidades)
        devueltas = devueltas or [0] * len(cantidades)
        r = RecepcionMercancia(
            empresa=self.empresa, orden=orden, proveedor=orden.proveedor,
            fecha_recepcion=timezone.localdate(), numero_factura_proveedor='F-100',
        )
        lineas = [
            {'item_orden': it, 'recibida': c, 'danada': d, 'devuelta': v, 'faltante': 0,
             'costo': it.costo_unitario, 'precio_venta': None, 'observacion': ''}
            for it, c, d, v in zip(orden.items.order_by('id'), cantidades, danadas, devueltas)
        ]
        svc.guardar_recepcion(r, lineas, self.admin)
        if confirmar:
            svc.confirmar_recepcion(r, self.admin)
        r.refresh_from_db()
        return r


class OrdenTests(Base):
    def test_recepcion_de_orden_con_servicio_no_mueve_su_stock(self):
        self.p1.inventariable = False
        self.p1.save(update_fields=['inventariable'])
        orden = self.nueva_orden()
        self.client.force_login(self.admin)
        formulario = self.client.get(reverse('purchases:recepcion_create', args=[orden.pk]))
        self.assertContains(formulario, reverse('inventory:product_update', args=[self.p1.pk]))
        self.assertContains(formulario, 'Servicio')
        self.recepcion(orden, [10, 5])
        self.assertEqual(self.stock(self.p1), 0)
        self.assertEqual(self.stock(self.p2), 5)
        self.assertFalse(MovimientoInventario.objects.filter(empresa=self.empresa, producto=self.p1).exists())
        orden.refresh_from_db()
        self.assertEqual(orden.estado, OrdenCompra.Estado.RECIBIDA)

    def test_totales_y_consecutivos(self):
        o1 = self.nueva_orden(aprobar=False, iva='19', descuento_pct='10')
        # subtotal = 10*1000 + (5*3000-500) = 24.500; dto 10% = 2.450; base 22.050; IVA 19% = 4.189,50
        self.assertEqual(o1.subtotal, Decimal('24500.00'))
        self.assertEqual(o1.descuento_valor, Decimal('2450.00'))
        self.assertEqual(o1.iva_valor, Decimal('4189.50'))
        self.assertEqual(o1.total, Decimal('26239.50'))
        o2 = self.nueva_orden(aprobar=False)
        self.assertEqual((o1.numero, o2.numero), ('OC-000001', 'OC-000002'))

    def test_totales_coinciden_con_compra(self):
        orden = self.nueva_orden(aprobar=False, iva='19', descuento_pct='10')
        compra = Compra.objects.create(
            empresa=self.empresa, proveedor=self.proveedor, descuento_porcentaje=10, iva_porcentaje=19)
        from purchases.models import ItemCompra
        for it in orden.items.all():
            ItemCompra.objects.create(compra=compra, producto=it.producto, cantidad=it.cantidad,
                                      costo_unitario=it.costo_unitario, descuento=it.descuento)
        compra.recalcular()
        self.assertEqual(compra.total, orden.total)

    def test_consecutivo_independiente_por_empresa(self):
        otra = _empresa('Otra', '900500000-1')
        self.assertEqual(ConsecutivoCompras.siguiente(self.empresa, 'OC'), 'OC-000001')
        self.assertEqual(ConsecutivoCompras.siguiente(otra, 'OC'), 'OC-000001')
        self.assertEqual(ConsecutivoCompras.siguiente(self.empresa, 'OC'), 'OC-000002')

    def test_crear_y_aprobar_no_mueven_inventario(self):
        self.nueva_orden(aprobar=True)
        self.assertEqual(self.stock(self.p1), 0)
        self.assertEqual(self.stock(self.p2), 0)
        self.assertFalse(MovimientoInventario.objects.filter(empresa=self.empresa).exists())

    def test_validaciones(self):
        with self.assertRaises(ValueError):
            svc.guardar_orden(OrdenCompra(empresa=self.empresa, proveedor=self.proveedor), [], self.admin)
        with self.assertRaises(ValueError):
            svc.guardar_orden(OrdenCompra(empresa=self.empresa, proveedor=self.proveedor), [
                {'producto': self.p1, 'cantidad': 0, 'costo': Decimal('1'), 'descuento': Decimal('0')}], self.admin)

    def test_flujo_de_estados_y_edicion(self):
        orden = self.nueva_orden(aprobar=False)
        with self.assertRaises(ValueError):   # no se aprueba un borrador sin enviarlo
            svc.aprobar_orden(orden, self.admin)
        svc.enviar_a_aprobacion(orden, self.admin)
        self.assertEqual(orden.estado, 'pendiente')
        svc.aprobar_orden(orden, self.admin)
        orden.refresh_from_db()
        self.assertEqual(orden.estado, 'aprobada')
        self.assertEqual(orden.aprobado_por, self.admin)
        with self.assertRaises(ValueError):   # aprobada ya no se edita
            svc.guardar_orden(orden, [
                {'producto': self.p1, 'cantidad': 1, 'costo': Decimal('1'), 'descuento': Decimal('0')}], self.admin)

    def test_cancelar_requiere_motivo_y_no_toca_inventario(self):
        orden = self.nueva_orden()
        with self.assertRaises(ValueError):
            svc.cancelar_orden(orden, self.admin, '')
        svc.cancelar_orden(orden, self.admin, 'Proveedor sin stock')
        orden.refresh_from_db()
        self.assertEqual(orden.estado, 'cancelada')
        self.assertEqual(self.stock(self.p1), 0)
        with self.assertRaises(ValueError):
            svc.cancelar_orden(orden, self.admin, 'otra vez')

    def test_no_se_cancela_con_mercancia_recibida(self):
        orden = self.nueva_orden()
        self.recepcion(orden, [4, 0])
        with self.assertRaises(ValueError):
            svc.cancelar_orden(orden, self.admin, 'tarde')


class RecepcionTests(Base):
    def test_borrador_de_recepcion_no_mueve_inventario(self):
        orden = self.nueva_orden()
        self.recepcion(orden, [10, 5], confirmar=False)
        self.assertEqual(self.stock(self.p1), 0)

    def test_no_se_recibe_sin_aprobar(self):
        orden = self.nueva_orden(aprobar=False)
        r = RecepcionMercancia(empresa=self.empresa, orden=orden, proveedor=self.proveedor,
                               fecha_recepcion=timezone.localdate())
        with self.assertRaises(ValueError):
            svc.guardar_recepcion(r, [{'item_orden': orden.items.first(), 'recibida': 1, 'danada': 0,
                                       'devuelta': 0, 'faltante': 0, 'costo': Decimal('1'),
                                       'precio_venta': None, 'observacion': ''}], self.admin)

    def test_parcial_y_total_cambian_estado_y_stock(self):
        orden = self.nueva_orden()
        r1 = self.recepcion(orden, [4, 0])
        orden.refresh_from_db()
        self.assertEqual(orden.estado, 'parcial')
        self.assertEqual(self.stock(self.p1), 4)
        self.assertEqual(self.stock(self.p2), 0)
        self.assertEqual(r1.estado, 'confirmada')
        self.recepcion(orden, [6, 5])
        orden.refresh_from_db()
        self.assertEqual(orden.estado, 'recibida')
        self.assertEqual((self.stock(self.p1), self.stock(self.p2)), (10, 5))
        self.assertEqual(orden.porcentaje_recibido, 100)

    def test_kardex_un_movimiento_por_linea_con_documento(self):
        orden = self.nueva_orden()
        r = self.recepcion(orden, [10, 5])
        movs = MovimientoInventario.objects.filter(empresa=self.empresa, origen='compra')
        self.assertEqual(movs.count(), 2)
        self.assertTrue(all(m.documento == r.numero for m in movs))
        self.assertEqual(sum(m.cantidad for m in movs), 15)

    def test_doble_confirmacion_no_duplica(self):
        orden = self.nueva_orden()
        r = self.recepcion(orden, [10, 5])
        with self.assertRaises(ValueError):
            svc.confirmar_recepcion(r, self.admin)
        self.assertEqual(self.stock(self.p1), 10)
        self.assertEqual(MovimientoInventario.objects.filter(empresa=self.empresa).count(), 2)

    def test_danados_y_devueltos_no_entran(self):
        orden = self.nueva_orden()
        r = self.recepcion(orden, [10, 5], danadas=[2, 0], devueltas=[1, 1])
        self.assertEqual(self.stock(self.p1), 7)
        self.assertEqual(self.stock(self.p2), 4)
        self.assertEqual((r.total_danado, r.total_devuelto, r.total_aceptado), (2, 2, 11))
        orden.refresh_from_db()
        self.assertEqual(orden.estado, 'parcial')      # lo rechazado sigue pendiente
        self.assertEqual(orden.items.get(producto=self.p1).pendiente, 3)

    def test_no_se_acepta_mas_de_lo_pendiente(self):
        orden = self.nueva_orden()
        with self.assertRaises(ValueError):
            self.recepcion(orden, [11, 0])
        self.recepcion(orden, [8, 0])
        with self.assertRaises(ValueError):
            self.recepcion(orden, [3, 0])
        self.assertEqual(self.stock(self.p1), 8)

    def test_danado_mas_devuelto_no_supera_recibido(self):
        orden = self.nueva_orden()
        with self.assertRaises(ValueError):
            self.recepcion(orden, [2, 0], danadas=[2, 0], devueltas=[1, 0])

    def test_costo_promedio_y_precio_venta(self):
        orden = self.nueva_orden()
        r = RecepcionMercancia(empresa=self.empresa, orden=orden, proveedor=self.proveedor,
                               fecha_recepcion=timezone.localdate())
        it = orden.items.order_by('id').first()
        svc.guardar_recepcion(r, [{'item_orden': it, 'recibida': 10, 'danada': 0, 'devuelta': 0, 'faltante': 0,
                                   'costo': Decimal('1200'), 'precio_venta': Decimal('2500'),
                                   'observacion': ''}], self.admin)
        svc.confirmar_recepcion(r, self.admin)
        pe = ProductoEmpresa.objects.get(producto=self.p1, empresa=self.empresa)
        self.assertEqual(pe.costo_promedio, Decimal('1200.00'))
        self.assertEqual(pe.precio_venta, Decimal('2500.00'))

    def test_anular_borrador_y_no_confirmada(self):
        orden = self.nueva_orden()
        r = self.recepcion(orden, [1, 0], confirmar=False)
        svc.anular_recepcion_borrador(r, self.admin)
        with self.assertRaises(ValueError):
            svc.confirmar_recepcion(r, self.admin)
        r2 = self.recepcion(orden, [1, 0])
        with self.assertRaises(ValueError):
            svc.anular_recepcion_borrador(r2, self.admin)


class FacturaTests(Base):
    def setUp(self):
        super().setUp()
        self.banco = self.company.metodos_pago.get(codigo='banco-bancolombia')

    def test_factura_credito_crea_cxp_sin_duplicar_stock(self):
        orden = self.nueva_orden(iva='19')
        r = self.recepcion(orden, [10, 5])
        compra = svc.generar_factura(r, self.admin, forma_pago='credito')
        compra.refresh_from_db()
        self.assertEqual(compra.estado, 'confirmada')
        self.assertEqual(compra.total, orden.total)
        cxp = CuentaPorPagar.objects.get(compra=compra)
        self.assertEqual(cxp.saldo_pendiente, compra.total)
        self.assertEqual(cxp.fecha_vencimiento, compra.fecha_confirmacion.date() + timedelta(days=30))
        self.assertEqual((self.stock(self.p1), self.stock(self.p2)), (10, 5))   # no se suma otra vez
        self.assertEqual(MovimientoInventario.objects.filter(empresa=self.empresa).count(), 2)

    def test_factura_contado_con_banco_descuenta_saldo(self):
        tesoreria.registrar(self.banco, M.Tipo.INGRESO, 1_000_000, 'Saldo inicial')
        orden = self.nueva_orden()
        r = self.recepcion(orden, [10, 5])
        compra = svc.generar_factura(r, self.admin, forma_pago='contado', metodo_pago=self.banco)
        self.assertEqual(compra.estado_pago, 'pagada')
        self.assertEqual(tesoreria.saldo(self.banco), Decimal('1000000') - compra.total)
        self.assertEqual(self.stock(self.p1), 10)

    def test_factura_solo_una_vez_y_solo_confirmada(self):
        orden = self.nueva_orden()
        borrador = self.recepcion(orden, [1, 0], confirmar=False)
        with self.assertRaises(ValueError):
            svc.generar_factura(borrador, self.admin, forma_pago='credito')
        r = self.recepcion(orden, [10, 5])
        svc.generar_factura(r, self.admin, forma_pago='credito')
        with self.assertRaises(ValueError):
            svc.generar_factura(r, self.admin, forma_pago='credito')
        self.assertEqual(Compra.objects.filter(empresa=self.empresa).count(), 1)

    def test_factura_parcial_factura_solo_lo_aceptado(self):
        orden = self.nueva_orden()
        r = self.recepcion(orden, [4, 0], danadas=[1, 0])
        compra = svc.generar_factura(r, self.admin, forma_pago='credito')
        self.assertEqual(compra.items.get().cantidad, 3)
        self.assertEqual(compra.subtotal, Decimal('3000.00'))

    def test_contado_sin_fondos_revierte_todo(self):
        orden = self.nueva_orden()
        r = self.recepcion(orden, [10, 5])
        with self.assertRaises(Exception):
            svc.generar_factura(r, self.admin, forma_pago='contado', metodo_pago=self.banco)
        r.refresh_from_db()
        self.assertIsNone(r.compra)
        self.assertFalse(Compra.objects.filter(empresa=self.empresa).exists())
        self.assertEqual(self.stock(self.p1), 10)    # la recepción sigue confirmada

    def test_compra_normal_sigue_sumando_stock(self):
        """Regresión: el flujo de Nueva compra no cambia."""
        from purchases import services
        from purchases.models import ItemCompra
        c = Compra.objects.create(empresa=self.empresa, proveedor=self.proveedor, creado_por=self.admin,
                                  forma_pago='credito', iva_porcentaje=0)
        ItemCompra.objects.create(compra=c, producto=self.p1, cantidad=7, costo_unitario=1000)
        c.recalcular()
        services.confirmar_compra(c, usuario=self.admin)
        self.assertEqual(self.stock(self.p1), 7)


class VistasTests(Base):
    def entrar(self, usuario, empresa=None):
        self.client.force_login(usuario)
        s = self.client.session
        s['empresa_activa_id'] = (empresa or self.empresa).pk
        s.save()

    def test_listados_detalle_e_impresion(self):
        orden = self.nueva_orden()
        r = self.recepcion(orden, [10, 5])
        self.entrar(self.admin)
        for nombre, args in [
            ('orden_list', []), ('orden_detail', [orden.pk]), ('orden_print', [orden.pk]),
            ('orden_create', []), ('orden_edit', None),
            ('recepcion_list', []), ('recepcion_detail', [r.pk]), ('recepcion_print', [r.pk]),
            ('recepcion_facturar', [r.pk]),
        ]:
            if args is None:
                continue          # aprobada: ya no es editable (se prueba aparte)
            resp = self.client.get(reverse(f'purchases:{nombre}', args=args))
            self.assertEqual(resp.status_code, 200, nombre)
            if nombre == 'orden_print':
                self.assertEqual(resp['Content-Type'], 'application/pdf')
                self.assertTrue(resp['Content-Disposition'].startswith('inline'))
                self.assertIn(b'/MediaBox [ 0 0 595.2756 841.8898 ]', resp.content)
        self.assertEqual(self.client.get(reverse('purchases:orden_edit', args=[orden.pk])).status_code, 404)

    def test_filtros_y_buscador(self):
        orden = self.nueva_orden()
        r = self.recepcion(orden, [10, 5])
        self.entrar(self.admin)
        resp = self.client.get(reverse('purchases:orden_list'), {'q': 'OC-000001'})
        self.assertContains(resp, 'OC-000001')
        resp = self.client.get(reverse('purchases:orden_list'), {'estado': 'cancelada'})
        self.assertNotContains(resp, 'OC-000001')
        resp = self.client.get(reverse('purchases:recepcion_list'), {'q': 'F-100'})
        self.assertContains(resp, r.numero)
        resp = self.client.get(reverse('purchases:recepcion_list'), {'proveedor': self.proveedor.pk})
        self.assertContains(resp, r.numero)
        resp = self.client.get(reverse('purchases:recepcion_list'), {'fecha_desde': '2999-01-01'})
        self.assertNotContains(resp, r.numero)

    def test_crear_orden_por_post_y_recibir_por_post(self):
        self.entrar(self.admin)
        resp = self.client.post(reverse('purchases:orden_create'), {
            'proveedor': self.proveedor.pk, 'forma_pago': 'credito', 'descuento_porcentaje': '0',
            'iva_porcentaje': '19', 'accion': 'enviar',
            'producto_id': [self.p1.pk], 'cantidad': ['10'], 'costo_unitario': ['1000'], 'descuento_item': ['0'],
        })
        orden = OrdenCompra.objects.get()
        self.assertRedirects(resp, reverse('purchases:orden_detail', args=[orden.pk]))
        self.assertEqual(orden.estado, 'pendiente')
        self.assertEqual(self.stock(self.p1), 0)
        self.client.post(reverse('purchases:orden_aprobar', args=[orden.pk]))
        orden.refresh_from_db()
        self.assertEqual(orden.estado, 'aprobada')
        self.assertEqual(self.stock(self.p1), 0)
        item = orden.items.get()
        self.client.post(reverse('purchases:recepcion_create', args=[orden.pk]), {
            'fecha_recepcion': timezone.localdate().isoformat(), 'numero_factura_proveedor': 'F-9',
            'accion': 'confirmar', 'item_id': [item.pk], 'recibida': ['6'], 'danada': ['1'],
            'devuelta': ['0'], 'faltante': ['0'], 'costo': ['1000'], 'precio_venta': [''], 'observacion': [''],
        })
        self.assertEqual(self.stock(self.p1), 5)
        orden.refresh_from_db()
        self.assertEqual(orden.estado, 'parcial')

    def test_confirmar_fallida_no_deja_borrador_duplicado(self):
        orden = self.nueva_orden()
        item = orden.items.order_by('id').first()
        self.entrar(self.admin)
        self.client.post(reverse('purchases:recepcion_create', args=[orden.pk]), {
            'fecha_recepcion': timezone.localdate().isoformat(), 'accion': 'confirmar',
            'item_id': [item.pk], 'recibida': ['99'], 'danada': ['0'], 'devuelta': ['0'],
            'faltante': ['0'], 'costo': ['1000'], 'precio_venta': [''], 'observacion': [''],
        })
        self.assertFalse(RecepcionMercancia.objects.exists())

    def test_aislamiento_multiempresa(self):
        orden = self.nueva_orden()
        r = self.recepcion(orden, [10, 5])
        otra = _empresa('Otra', '900600000-1')
        intruso = User.objects.create_user(username='x', password='x', role='admin', empresa=otra, email='x@x.com')
        self.entrar(intruso, otra)
        for nombre, pk in [('orden_detail', orden.pk), ('orden_print', orden.pk),
                           ('recepcion_detail', r.pk), ('recepcion_print', r.pk), ('recepcion_facturar', r.pk)]:
            self.assertEqual(self.client.get(reverse(f'purchases:{nombre}', args=[pk])).status_code, 404, nombre)
        self.assertEqual(self.client.post(reverse('purchases:orden_aprobar', args=[orden.pk])).status_code, 404)
        self.assertNotContains(self.client.get(reverse('purchases:orden_list')), orden.numero)

    def test_permisos_por_rol(self):
        orden = self.nueva_orden(aprobar=False)
        svc.enviar_a_aprobacion(orden, self.admin)
        cajero = User.objects.create_user(username='caj', password='x', role='cajero', empresa=self.empresa, email='c@x.com')
        vendedor = User.objects.create_user(username='ven', password='x', role='vendedor', empresa=self.empresa, email='v@x.com')
        self.entrar(cajero)
        self.assertEqual(self.client.get(reverse('purchases:orden_list')).status_code, 403)
        self.entrar(vendedor)
        self.assertEqual(self.client.get(reverse('purchases:orden_list')).status_code, 200)
        self.assertEqual(self.client.post(reverse('purchases:orden_aprobar', args=[orden.pk])).status_code, 403)
        orden.refresh_from_db()
        self.assertEqual(orden.estado, 'pendiente')

    def test_modulo_inactivo_bloquea(self):
        EmpresaModulo.objects.filter(empresa=self.empresa, modulo__codigo='compras').update(activo=False)
        self.entrar(self.admin)
        self.assertEqual(self.client.get(reverse('purchases:orden_list')).status_code, 403)

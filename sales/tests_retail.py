from decimal import Decimal

from django.urls import reverse
from django.utils import timezone

from accounting import services as contabilidad, services_movimientos as asientos
from accounting.integraciones import _venta
from cashregister.services import calcular_ventas_por_metodo
from clients.models import Client
from sales.models import CuponDescuento, Sale
from sales.tests_notas import BaseNotas
from tienda import services as tienda
from tienda.tests import TiendaBase


class VentaConvenioTests(BaseNotas):
    def test_cupon_mixto_y_recaudo_en_extracto(self):
        cuenta = contabilidad.crear_cuenta(self.matriz, self.dueno, {
            'codigo': '139911', 'nombre': 'Convenios por cobrar', 'acepta_movimiento': True,
        })
        tercero = Client.objects.create(empresa=self.matriz, documento='90000001', nombre='Caja de ejemplo')
        convenio = self.company.metodos_pago.create(
            nombre='Convenio local', tercero_convenio=tercero, cuenta_convenio=cuenta, exige_autorizacion=True,
        )
        cupon = CuponDescuento.objects.create(
            empresa=self.matriz, codigo='RETAIL', valor_fijo=Decimal('500'), compra_minima=2000,
            producto=self.producto, max_usos=1,
        )
        datos = {
            'origen': 'pos', 'cliente': self.cliente.pk, 'descuento_porcentaje': '0',
            'producto_id': [self.producto.pk], 'cantidad': ['2'], 'precio_unitario': ['2000'],
            'descuento_item': ['0'], 'cupon_codigo': 'retail',
            'pago_metodo': [self.efectivo.pk, convenio.pk], 'pago_valor': ['1500', '2000'],
        }
        preview = self.client.post(reverse('sales:validar_cupon_pos'), datos)
        self.assertEqual(preview.status_code, 200, preview.content)
        self.assertEqual(preview.json()['descuento'], '500.00')
        venta_url = reverse('sales:sale_create')
        stock = self.pe().stock
        invalida = self.client.post(venta_url, datos)
        self.assertEqual(invalida.status_code, 200)
        self.assertFalse(Sale.objects.exists())
        self.assertEqual(self.pe().stock, stock)
        cupon.refresh_from_db()
        self.assertEqual(cupon.usos, 0)

        self.assertEqual(self.client.post(venta_url, {**datos, f'pago_autorizacion_{convenio.pk}': 'AUT-123'}).status_code, 302)
        venta = Sale.objects.get()
        self.assertEqual((venta.total, venta.descuento_valor), (3500, 500))
        pago = venta.pagos.get(metodo_pago=convenio)
        self.assertEqual((pago.cuenta_convenio, pago.tercero_convenio, pago.autorizacion_convenio),
                         (cuenta, tercero, 'AUT-123'))
        self.assertEqual(self.pe().stock, stock - 2)
        filas, total = calcular_ventas_por_metodo(self.sesion)
        self.assertEqual(total, 3500)
        self.assertEqual(next(f['total'] for f in filas if f['es_convenio']), 2000)

        cfg = contabilidad.obtener_o_crear_config(self.matriz)
        for campo, codigo in (
            ('cuenta_caja', '110505'), ('cuenta_banco', '111005'), ('cuenta_ingresos_ventas', '413501'),
            ('cuenta_iva_generado', '240805'), ('cuenta_costo_ventas', '613501'), ('cuenta_inventario_compras', '143501'),
        ):
            setattr(cfg, campo, contabilidad.crear_cuenta(self.matriz, self.dueno, {
                'codigo': codigo, 'nombre': campo, 'acepta_movimiento': True,
            }))
        cfg.save()
        partidas, _, _ = _venta(cfg, venta)
        self.assertEqual(next(p['debito'] for p in partidas if p['cuenta'] == cuenta.pk), 2000)
        banco = self.company.metodos_pago.create(nombre='Banco de prueba')
        hoy = timezone.localdate()
        asiento = asientos.crear_asiento(self.matriz, self.dueno, fecha=hoy, concepto='Recaudo del convenio', lineas=[
            {'cuenta': cfg.cuenta_banco_id, 'debito': 2000},
            {'cuenta': cuenta.pk, 'credito': 2000},
        ])
        extracto = asientos.crear_extracto(self.matriz, self.dueno, metodo_pago_id=banco.pk,
                                          fecha_inicio=hoy, fecha_fin=hoy, saldo_inicial=0, saldo_final=2000)
        linea = asientos.agregar_linea_extracto(extracto, fecha=hoy, descripcion='Transferencia', valor=2000)
        debito = asiento.lineas.get(debito=2000)
        asientos.conciliar_convenios(linea, [pago.pk], debito.pk)
        pago.refresh_from_db()
        self.assertEqual(pago.extracto_convenio_id, linea.pk)
        with self.assertRaises(ValueError):
            asientos.conciliar_convenios(linea, [pago.pk], debito.pk)
        asientos.desconciliar_linea(linea)
        pago.refresh_from_db()
        self.assertIsNone(pago.extracto_convenio_id)


class CuponWebRetailTests(TiendaBase):
    def test_tope_y_limite_por_documento_en_checkout(self):
        cupon = CuponDescuento.objects.create(
            empresa=self.a, codigo='BIENVENIDA', porcentaje=15, descuento_maximo=Decimal('5000'),
            max_usos_cliente=1, categoria=self.pa_visible.producto.categoria,
        )
        lineas = {self.pa_visible.producto_id: 1}
        datos = self.datos(cliente_documento='10.101', cupon_codigo='bienvenida')
        pedido, creado = tienda.crear_pedido(self.a, lineas, datos)
        self.assertTrue(creado)
        self.assertEqual((pedido.total, pedido.cupon_descuento, pedido.cupon_documento), (95000, 5000, '10101'))
        with self.assertRaisesMessage(tienda.TiendaError, 'ya agotó'):
            tienda.crear_pedido(self.a, lineas, {**datos, 'cliente_documento': '10101'})
        cupon.refresh_from_db()
        self.assertEqual(cupon.usos, 1)
        self.assertEqual(self.stock(self.pa_visible), 2)

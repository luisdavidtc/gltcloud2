"""Regresión: venta a crédito con consecutivos de factura POR EMPRESA.

Bug: `Sale.invoice_number` era único de forma global, pero cada empresa
numera desde 1; la primera venta de la segunda empresa lanzaba
IntegrityError (error 500) y no quedaba venta, factura ni crédito.

Ejecutar con: python manage.py test creditos.tests_factura_empresas
"""

from decimal import Decimal

from django.urls import reverse

from cashregister.models import CashMovement, CashSession
from clients.models import Client
from creditos.models import Credito
from creditos.tests import BaseCreditos, arqueo
from inventory.models import Category, MovimientoInventario, Product, ProductoEmpresa
from sales.models import Sale


class VentaCreditoDosEmpresasTests(BaseCreditos):

    def setUp(self):
        super().setUp()
        # Segunda empresa con su propia caja, producto y cliente.
        self.company2 = type(self.company).para_empresa(self.otra)
        self.cliente2 = Client.objects.create(empresa=self.otra, nombre='Beto', apellido='Gómez', documento='2020')
        cat2 = Category.objects.create(empresa=self.otra, nombre='General')
        self.producto2 = Product.objects.create(
            empresa=self.otra, codigo='P2', nombre='Cargador', categoria=cat2, precio_compra=20000, precio_venta=40000)
        ProductoEmpresa.objects.update_or_create(
            producto=self.producto2, empresa=self.otra, defaults={'stock': 5, 'precio_venta': 40000, 'precio_compra': 20000})
        self.sesion2 = CashSession.objects.create(
            empresa=self.otra, usuario=self.admin2, saldo_inicial=0, apertura_denominaciones=arqueo(**{'100000': 1}))

    def _vender_otra(self, abono=None):
        self.entrar(self.admin2, self.otra)
        efectivo2 = self.company2.metodos_pago.get(codigo='efectivo')
        datos = {
            'origen': 'pos', 'cliente': self.cliente2.pk, 'descuento_porcentaje': '0',
            'producto_id': [self.producto2.pk], 'cantidad': [1], 'precio_unitario': ['40000'],
            'descuento_item': ['0'], 'venta_credito': '1',
            'pago_metodo': [efectivo2.pk] if abono else [], 'pago_valor': [str(abono)] if abono else [],
        }
        return self.client.post(reverse('sales:sale_create'), datos)

    def test_segunda_empresa_puede_vender_a_credito_con_su_propio_consecutivo(self):
        r1 = self.vender(abonos=[(self.efectivo, 30000)])
        self.assertEqual(r1.status_code, 302)
        r2 = self._vender_otra(abono=10000)
        self.assertEqual(r2.status_code, 302, getattr(r2, 'content', b'')[:300])

        v1 = Sale.objects.get(empresa=self.empresa)
        v2 = Sale.objects.get(empresa=self.otra)
        self.assertEqual((v1.invoice_number, v2.invoice_number), (1, 1))   # cada empresa numera desde 1
        c2 = Credito.objects.get(empresa=self.otra)
        self.assertEqual((c2.venta_id, c2.saldo_pendiente, c2.abono_inicial), (v2.pk, Decimal('30000'), Decimal('10000')))
        self.assertEqual(Credito.objects.count(), 2)

    def test_flujo_completo_empresa_dos_cliente_inventario_caja_y_listado(self):
        self.vender(abonos=[(self.efectivo, 30000)])
        self._vender_otra(abono=10000)
        pe2 = ProductoEmpresa.objects.get(producto=self.producto2, empresa=self.otra)
        self.assertEqual(pe2.stock, 4)                                            # inventario
        mov = MovimientoInventario.objects.filter(empresa=self.otra, origen='venta')
        self.assertEqual(mov.count(), 1)                                           # sin duplicados
        self.assertEqual(self.cliente2.para_empresa(self.otra).saldo_utilizado, Decimal('30000'))   # cliente
        self.assertEqual(CashMovement.objects.filter(sesion=self.sesion2).count(), 1)  # abono inicial en caja de ESA empresa
        self.assertEqual(CashMovement.objects.filter(sesion=self.sesion).count(), 1)
        # Créditos activos de la empresa 2: solo el suyo, con su saldo.
        r = self.client.get(reverse('creditos:credito_list'))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'Beto')
        self.assertNotContains(r, 'Ana')
        venta = Sale.objects.get(empresa=self.otra)
        self.assertEqual(self.client.get(reverse('sales:sale_detail', args=[venta.pk])).status_code, 200)
        self.assertEqual(self.client.get(reverse('sales:sale_print', args=[venta.pk])).status_code, 200)

    def test_consecutivos_siguen_correlativos_en_cada_empresa(self):
        self.vender(abonos=[(self.efectivo, 30000)])
        self.vender(abonos=[(self.efectivo, 30000)])
        self._vender_otra(abono=10000)
        self.assertEqual(sorted(Sale.objects.filter(empresa=self.empresa).values_list('invoice_number', flat=True)), [1, 2])
        self.assertEqual(list(Sale.objects.filter(empresa=self.otra).values_list('invoice_number', flat=True)), [1])

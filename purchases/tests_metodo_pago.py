"""
Compras pagadas con un método que lleva saldo (BANCO BANCOLOMBIA, CAJA
MAYOR…): descuentan de su saldo sin exigir caja abierta. Sin método o con
Efectivo, el flujo de caja de siempre queda intacto.
"""

from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from company import tesoreria
from company.models import Company, MovimientoMetodoPago, PaymentMethod
from inventory.models import Category, Product, ProductoEmpresa
from platform_admin.models import EmpresaModulo, Modulo
from providers.models import Proveedor
from purchases import services
from purchases.forms import CompraForm
from purchases.models import Compra, CuentaPorPagar, ItemCompra
from tenants.models import Empresa

CustomUser = get_user_model()
M = MovimientoMetodoPago


class CompraConMetodoDePagoTests(TestCase):

    def setUp(self):
        self.empresa = Empresa.objects.create(nombre_comercial='Tienda', nit='900300000-1', estado='activa')
        for codigo in ('compras', 'inventario', 'caja'):
            modulo, _ = Modulo.objects.get_or_create(codigo=codigo, defaults={'nombre': codigo.title()})
            EmpresaModulo.objects.update_or_create(empresa=self.empresa, modulo=modulo, defaults={'activo': True})
        self.admin = CustomUser.objects.create_user(
            username='admin', password='x', role='admin', empresa=self.empresa, email='a@x.com')
        self.company = Company.para_empresa(self.empresa)
        PaymentMethod.crear_predeterminados(self.company)
        tesoreria.asegurar_metodos_tesoreria(self.company)
        self.metodo = lambda codigo: self.company.metodos_pago.get(codigo=codigo)

        cat = Category.objects.create(empresa=self.empresa, nombre='General')
        self.producto = Product.objects.create(
            empresa=self.empresa, codigo='P1', nombre='Mouse', categoria=cat, precio_compra=1000, precio_venta=2000)
        ProductoEmpresa.objects.create(producto=self.producto, empresa=self.empresa, stock=0)
        self.proveedor = Proveedor.objects.create(empresa=self.empresa, razon_social='Prov SA', nit='800333444-1')

    # helpers
    def test_servicio_facturable_en_compra_sin_entrada_de_stock(self):
        self.producto.inventariable = False
        self.producto.save(update_fields=['inventariable'])
        compra = self.borrador(forma_pago=Compra.FormaPago.CREDITO)
        services.confirmar_compra(compra, usuario=self.admin)
        compra.refresh_from_db()
        self.assertEqual(self.stock(), 0)
        self.assertGreater(compra.total, 0)
        self.assertTrue(CuentaPorPagar.objects.filter(compra=compra).exists())

    def stock(self):
        return ProductoEmpresa.objects.get(producto=self.producto, empresa=self.empresa).stock

    def borrador(self, forma_pago='contado', metodo=None, cantidad=10, costo=1000):
        compra = Compra.objects.create(
            empresa=self.empresa, proveedor=self.proveedor, creado_por=self.admin,
            forma_pago=forma_pago, metodo_pago=metodo,
        )
        ItemCompra.objects.create(compra=compra, producto=self.producto, cantidad=cantidad, costo_unitario=costo)
        compra.recalcular()
        return compra

    def cargar(self, codigo, valor):
        tesoreria.registrar(self.metodo(codigo), M.Tipo.INGRESO, valor, 'Saldo inicial')

    def entrar(self):
        self.client.force_login(self.admin)
        s = self.client.session
        s['empresa_activa_id'] = self.empresa.pk
        s.save()

    def post_compra(self, metodo=None, forma_pago='contado', cantidad=10):
        datos = {
            'proveedor': self.proveedor.pk, 'forma_pago': forma_pago,
            'descuento_porcentaje': '0', 'iva_porcentaje': '0', 'accion': 'confirmar',
            'producto_id': [self.producto.pk], 'cantidad': [cantidad],
            'costo_unitario': ['1000'], 'descuento_item': ['0'],
        }
        if metodo is not None:
            datos['metodo_pago'] = metodo.pk
        return self.client.post(reverse('purchases:purchase_create'), datos)

    # --- servicio ---
    def test_paga_con_banco_descuenta_su_saldo_sin_exigir_caja(self):
        self.cargar('banco-bancolombia', 500000)
        compra = self.borrador(metodo=self.metodo('banco-bancolombia'))   # con IVA
        services.confirmar_compra(compra, usuario=self.admin)             # sin sesion_caja
        compra.refresh_from_db()
        self.assertEqual(compra.estado, Compra.Estado.CONFIRMADA)
        self.assertEqual(compra.estado_pago, Compra.EstadoPago.PAGADA)
        self.assertIsNone(compra.sesion_caja)
        self.assertEqual(self.stock(), 10)
        self.assertEqual(tesoreria.saldo(self.metodo('banco-bancolombia')), Decimal('500000') - compra.total)
        egreso = M.objects.get(origen='compra')
        self.assertEqual((egreso.tipo, egreso.valor, egreso.compra_id), ('egreso', compra.total, compra.pk))

    def test_precio_digitado_incluye_iva_y_el_banco_paga_el_total_digitado(self):
        self.entrar()
        self.cargar('banco-bancolombia', 100000)
        banco = self.metodo('banco-bancolombia')
        pagina = self.client.get(reverse('purchases:purchase_create'))
        self.assertContains(pagina, 'name="costos_incluyen_iva"')
        self.assertContains(pagina, '<option value="1" selected>Sí</option>', html=True)
        respuesta = self.client.post(reverse('purchases:purchase_create'), {
            'proveedor': self.proveedor.pk, 'forma_pago': 'contado', 'metodo_pago': banco.pk,
            'descuento_porcentaje': '0', 'iva_porcentaje': '19', 'accion': 'confirmar',
            'producto_id': [self.producto.pk], 'cantidad': ['1'],
            'costo_unitario': ['32000'], 'descuento_item': ['0'], 'costos_incluyen_iva': '1',
        })
        compra = Compra.objects.get(empresa=self.empresa)
        self.assertEqual(respuesta.status_code, 302)
        self.assertTrue(compra.costos_incluyen_iva)
        self.assertEqual(compra.total, Decimal('32000.00'))
        self.assertEqual(compra.base_gravable, Decimal('26890.76'))
        self.assertEqual(compra.iva_valor, Decimal('5109.24'))
        self.assertEqual(compra.items.get().costo_unitario, Decimal('32000.00'))
        self.assertEqual(self.producto.disponibilidad_en(self.empresa).precio_compra, Decimal('26890.76'))
        self.assertEqual(tesoreria.saldo(banco), Decimal('68000.00'))
        comprobante = self.client.get(reverse('purchases:purchase_pdf', args=[compra.pk]))
        self.assertEqual(comprobante.status_code, 200)
        self.assertTrue(b''.join(comprobante.streaming_content).startswith(b'%PDF'))

    def test_paga_con_caja_mayor(self):
        self.cargar('caja-mayor', 100000)
        compra = self.borrador(metodo=self.metodo('caja-mayor'))
        services.confirmar_compra(compra, usuario=self.admin)
        self.assertEqual(tesoreria.saldo(self.metodo('caja-mayor')), Decimal('100000') - compra.total)

    def test_saldo_insuficiente_revierte_toda_la_compra(self):
        self.cargar('banco-bbva', 5000)
        compra = self.borrador(metodo=self.metodo('banco-bbva'))          # necesita más de 5.000
        with self.assertRaises(ValueError) as ctx:
            services.confirmar_compra(compra, usuario=self.admin)
        self.assertIn('Saldo insuficiente', str(ctx.exception))
        compra.refresh_from_db()
        self.assertEqual(compra.estado, Compra.Estado.BORRADOR)
        self.assertEqual(self.stock(), 0)
        self.assertEqual(tesoreria.saldo(self.metodo('banco-bbva')), Decimal('5000'))
        self.assertFalse(M.objects.filter(origen='compra').exists())

    def test_sin_metodo_o_con_efectivo_sigue_exigiendo_caja_abierta(self):
        for metodo in (None, self.metodo('efectivo')):
            compra = self.borrador(metodo=metodo)
            with self.assertRaises(ValueError) as ctx:
                services.confirmar_compra(compra, usuario=self.admin)
            self.assertIn('caja abierta', str(ctx.exception))

    def test_a_credito_ignora_el_metodo_y_crea_cuenta_por_pagar(self):
        self.cargar('banco-bancolombia', 500000)
        compra = self.borrador(forma_pago='credito', metodo=self.metodo('banco-bancolombia'))
        services.confirmar_compra(compra, usuario=self.admin)
        self.assertTrue(CuentaPorPagar.objects.filter(compra=compra).exists())
        self.assertEqual(tesoreria.saldo(self.metodo('banco-bancolombia')), Decimal('500000'))
        self.assertFalse(M.objects.filter(origen='compra').exists())

    # --- formulario ---
    def test_formulario_ofrece_bancos_y_caja_mayor_pero_no_credito(self):
        form = CompraForm(empresa=self.empresa)
        codigos = set(form.fields['metodo_pago'].queryset.values_list('codigo', flat=True))
        self.assertTrue({'banco-bancolombia', 'banco-bbva', 'addi', 'caja-mayor', 'efectivo'} <= codigos)
        self.assertNotIn('credito', codigos)

    def test_formulario_a_credito_descarta_el_metodo(self):
        form = CompraForm(
            {'proveedor': self.proveedor.pk, 'forma_pago': 'credito', 'metodo_pago': self.metodo('addi').pk,
             'descuento_porcentaje': '0', 'iva_porcentaje': '0'},
            empresa=self.empresa,
        )
        self.assertTrue(form.is_valid(), form.errors)
        self.assertIsNone(form.cleaned_data['metodo_pago'])

    def test_formulario_no_acepta_metodos_de_otra_empresa(self):
        otra = Empresa.objects.create(nombre_comercial='Otra', nit='900999000-1', estado='activa')
        ajeno = Company.para_empresa(otra).metodos_pago.create(nombre='Nequi', codigo='nequi')
        form = CompraForm(
            {'proveedor': self.proveedor.pk, 'forma_pago': 'contado', 'metodo_pago': ajeno.pk,
             'descuento_porcentaje': '0', 'iva_porcentaje': '0'},
            empresa=self.empresa,
        )
        self.assertFalse(form.is_valid())
        self.assertIn('metodo_pago', form.errors)

    # --- vistas ---
    def test_formulario_de_compra_muestra_pagar_con(self):
        self.entrar()
        resp = self.client.get(reverse('purchases:purchase_create'))
        self.assertContains(resp, 'Pagar con')
        self.assertContains(resp, 'BANCO BANCOLOMBIA')

    def test_vista_confirma_pagando_con_banco_sin_caja_abierta(self):
        self.cargar('banco-bancolombia', 500000)
        self.entrar()
        resp = self.post_compra(metodo=self.metodo('banco-bancolombia'))
        self.assertEqual(resp.status_code, 302)
        compra = Compra.objects.get()
        self.assertEqual(compra.estado, Compra.Estado.CONFIRMADA)
        self.assertEqual(compra.metodo_pago, self.metodo('banco-bancolombia'))
        self.assertEqual(tesoreria.saldo(self.metodo('banco-bancolombia')), Decimal('500000') - compra.total)

    def test_vista_con_saldo_insuficiente_no_confirma_ni_mueve_nada(self):
        self.entrar()
        self.post_compra(metodo=self.metodo('banco-bbva'))
        self.assertFalse(Compra.objects.filter(estado=Compra.Estado.CONFIRMADA).exists())
        self.assertEqual(self.stock(), 0)
        self.assertFalse(M.objects.exists())

    def test_vista_sin_metodo_sigue_pidiendo_caja_abierta(self):
        self.entrar()
        self.post_compra()
        self.assertFalse(Compra.objects.filter(estado=Compra.Estado.CONFIRMADA).exists())
        self.assertEqual(self.stock(), 0)

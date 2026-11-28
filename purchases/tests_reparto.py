"""
Pruebas de la Fase 3 de sucursales: compra hecha en la empresa
principal, repartida a sucursales mediante traslados PENDIENTES que cada
sucursal debe confirmar.
"""

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from inventory import services as inv_services
from inventory.models import Category, Product, ProductoEmpresa, TransferenciaInventario
from platform_admin.models import EmpresaModulo, Modulo
from providers.models import Proveedor
from purchases import services
from purchases.models import Compra, CompraReparto, ItemCompra
from tenants.models import Empresa

CustomUser = get_user_model()
E = TransferenciaInventario.Estado


class CompraRepartoTests(TestCase):

    def setUp(self):
        self.matriz = Empresa.objects.create(nombre_comercial='Matriz', nit='900500500-1', es_principal=True)
        self.bogota = Empresa.objects.create(nombre_comercial='Bogota', nit='900500500-2', empresa_principal=self.matriz)
        self.cali = Empresa.objects.create(nombre_comercial='Cali', nit='900500500-3', empresa_principal=self.matriz)
        self.ajena = Empresa.objects.create(nombre_comercial='Ajena', nit='900600600-1')
        self.suc_ajena = Empresa.objects.create(nombre_comercial='SucAjena', nit='900600600-2', empresa_principal=self.ajena)

        for codigo in ('compras', 'inventario'):
            modulo, _ = Modulo.objects.get_or_create(codigo=codigo, defaults={'nombre': codigo.title()})
            for e in (self.matriz, self.bogota, self.cali, self.ajena, self.suc_ajena):
                EmpresaModulo.objects.get_or_create(empresa=e, modulo=modulo, defaults={'activo': True})

        self.dueno = CustomUser.objects.create_user(
            username='dueno', password='x', role='admin', empresa=self.matriz, email='d@m.com')
        self.comprador = CustomUser.objects.create_user(
            username='comp', password='x', role='compras', empresa=self.matriz, email='c@m.com')
        self.admin_bogota = CustomUser.objects.create_user(
            username='admb', password='x', role='admin', empresa=self.bogota, email='a@b.com')

        cat = Category.objects.create(empresa=self.matriz, nombre='General')
        self.producto = Product.objects.create(
            empresa=self.matriz, codigo='P1', nombre='Mouse', categoria=cat, precio_compra=1000, precio_venta=2000)
        self.otro = Product.objects.create(
            empresa=self.matriz, codigo='P2', nombre='Teclado', categoria=cat, precio_compra=5000, precio_venta=9000)
        for p in (self.producto, self.otro):
            ProductoEmpresa.objects.create(producto=p, empresa=self.matriz, stock=0)
            ProductoEmpresa.objects.create(producto=p, empresa=self.bogota, stock=0)
        ProductoEmpresa.objects.create(producto=self.producto, empresa=self.cali, stock=0)
        # `otro` NO está habilitado en Cali.

        self.proveedor = Proveedor.objects.create(empresa=self.matriz, razon_social='Prov SA', nit='800111222-1')

    # helpers
    def stock(self, producto, empresa):
        pe = ProductoEmpresa.objects.filter(producto=producto, empresa=empresa).first()
        return pe.stock if pe else None

    def entrar(self, usuario, empresa):
        self.client.force_login(usuario)
        s = self.client.session
        s['empresa_activa_id'] = empresa.pk
        s.save()

    def borrador(self, cantidad=10, costo=1000, producto=None):
        compra = Compra.objects.create(
            empresa=self.matriz, proveedor=self.proveedor, creado_por=self.dueno,
            forma_pago=Compra.FormaPago.CREDITO,
        )
        ItemCompra.objects.create(compra=compra, producto=producto or self.producto, cantidad=cantidad, costo_unitario=costo)
        compra.recalcular()
        return compra

    def post_compra(self, accion='confirmar', cantidad=10, reparto=(), producto=None, extra=None):
        datos = {
            'proveedor': self.proveedor.pk, 'forma_pago': 'credito',
            'descuento_porcentaje': '0', 'iva_porcentaje': '0', 'accion': accion,
            'producto_id': [(producto or self.producto).pk], 'cantidad': [cantidad],
            'costo_unitario': ['1000'], 'descuento_item': ['0'],
            'reparto_producto': [r[0].pk for r in reparto],
            'reparto_sucursal': [r[1].pk for r in reparto],
            'reparto_cantidad': [r[2] for r in reparto],
        }
        datos.update(extra or {})
        return self.client.post(reverse('purchases:purchase_create'), datos)

    # --- servicio ---
    def test_confirmar_crea_traslados_pendientes_y_no_toca_la_sucursal(self):
        compra = self.borrador(10, 1000)
        CompraReparto.objects.create(compra=compra, producto=self.producto, empresa_destino=self.bogota, cantidad=4)
        CompraReparto.objects.create(compra=compra, producto=self.producto, empresa_destino=self.cali, cantidad=3)
        services.confirmar_compra(compra, usuario=self.dueno)

        compra.refresh_from_db()
        self.assertEqual(compra.estado, Compra.Estado.CONFIRMADA)
        self.assertEqual(self.stock(self.producto, self.matriz), 3)   # 10 - 4 - 3 en tránsito
        self.assertEqual(self.stock(self.producto, self.bogota), 0)   # aún nada
        self.assertEqual(self.stock(self.producto, self.cali), 0)
        ts = TransferenciaInventario.objects.filter(compra_origen=compra)
        self.assertEqual(ts.count(), 2)
        self.assertTrue(all(t.estado == E.PENDIENTE for t in ts))
        self.assertEqual(str(ts.get(empresa_destino=self.bogota).costo_unitario), '1000.00')

    def test_la_sucursal_confirma_y_recibe_con_el_costo_de_la_compra(self):
        compra = self.borrador(10, 1000)
        CompraReparto.objects.create(compra=compra, producto=self.producto, empresa_destino=self.bogota, cantidad=4)
        services.confirmar_compra(compra, usuario=self.dueno)
        t = TransferenciaInventario.objects.get(compra_origen=compra)
        inv_services.confirmar_recepcion(t, self.admin_bogota, self.bogota)
        self.assertEqual(self.stock(self.producto, self.bogota), 4)
        self.assertEqual(self.stock(self.producto, self.matriz), 6)
        pe = ProductoEmpresa.objects.get(producto=self.producto, empresa=self.bogota)
        self.assertEqual(str(pe.costo_promedio), '1000.00')

    def test_si_la_sucursal_rechaza_el_stock_vuelve_a_la_principal(self):
        compra = self.borrador(10, 1000)
        CompraReparto.objects.create(compra=compra, producto=self.producto, empresa_destino=self.bogota, cantidad=4)
        services.confirmar_compra(compra, usuario=self.dueno)
        t = TransferenciaInventario.objects.get(compra_origen=compra)
        inv_services.rechazar_recepcion(t, self.admin_bogota, self.bogota, 'No era para mí')
        self.assertEqual(self.stock(self.producto, self.matriz), 10)
        self.assertEqual(self.stock(self.producto, self.bogota), 0)

    def test_reparto_mayor_a_lo_comprado_no_confirma_nada(self):
        compra = self.borrador(10, 1000)
        CompraReparto.objects.create(compra=compra, producto=self.producto, empresa_destino=self.bogota, cantidad=6)
        CompraReparto.objects.create(compra=compra, producto=self.producto, empresa_destino=self.cali, cantidad=5)
        with self.assertRaises(ValueError):
            services.confirmar_compra(compra, usuario=self.dueno)
        compra.refresh_from_db()
        self.assertEqual(compra.estado, Compra.Estado.BORRADOR)
        self.assertEqual(self.stock(self.producto, self.matriz), 0)
        self.assertFalse(TransferenciaInventario.objects.exists())

    def test_producto_no_habilitado_en_la_sucursal_revierte_toda_la_compra(self):
        compra = self.borrador(10, 5000, producto=self.otro)
        CompraReparto.objects.create(compra=compra, producto=self.otro, empresa_destino=self.cali, cantidad=2)
        with self.assertRaises(ValueError):
            services.confirmar_compra(compra, usuario=self.dueno)
        compra.refresh_from_db()
        self.assertEqual(compra.estado, Compra.Estado.BORRADOR)
        self.assertEqual(self.stock(self.otro, self.matriz), 0)   # la entrada se revirtió
        self.assertFalse(TransferenciaInventario.objects.exists())

    def test_compra_sin_reparto_funciona_como_antes(self):
        compra = self.borrador(10, 1000)
        services.confirmar_compra(compra, usuario=self.dueno)
        self.assertEqual(self.stock(self.producto, self.matriz), 10)
        self.assertFalse(TransferenciaInventario.objects.exists())

    # --- vistas ---
    def test_flujo_completo_por_vista(self):
        self.entrar(self.dueno, self.matriz)
        resp = self.post_compra(cantidad=10, reparto=[(self.producto, self.bogota, 4), (self.producto, self.cali, 2)])
        self.assertEqual(resp.status_code, 302)
        compra = Compra.objects.get()
        self.assertEqual(compra.estado, Compra.Estado.CONFIRMADA)
        self.assertEqual(self.stock(self.producto, self.matriz), 4)
        self.assertEqual(compra.transferencias.filter(estado=E.PENDIENTE).count(), 2)
        detalle = self.client.get(reverse('purchases:purchase_detail', args=[compra.pk]))
        self.assertContains(detalle, 'Pendiente de confirmar')

        # La sucursal entra a confirmar.
        t = compra.transferencias.get(empresa_destino=self.bogota)
        self.entrar(self.admin_bogota, self.bogota)
        self.client.post(reverse('inventory:traslado_confirmar', args=[t.pk]))
        self.assertEqual(self.stock(self.producto, self.bogota), 4)

    def test_borrador_guarda_reparto_sin_mover_stock_y_se_recarga_al_editar(self):
        self.entrar(self.dueno, self.matriz)
        self.post_compra(accion='borrador', cantidad=10, reparto=[(self.producto, self.bogota, 4)])
        compra = Compra.objects.get()
        self.assertEqual(compra.estado, Compra.Estado.BORRADOR)
        self.assertEqual(compra.repartos.count(), 1)
        self.assertEqual(self.stock(self.producto, self.matriz), 0)
        self.assertFalse(TransferenciaInventario.objects.exists())
        resp = self.client.get(reverse('purchases:purchase_edit', args=[compra.pk]))
        self.assertContains(resp, 'datosReparto')
        self.assertContains(resp, 'Bogota')

    def test_vista_rechaza_reparto_mayor_a_lo_comprado(self):
        self.entrar(self.dueno, self.matriz)
        self.post_compra(cantidad=5, reparto=[(self.producto, self.bogota, 6)])
        self.assertFalse(Compra.objects.filter(estado=Compra.Estado.CONFIRMADA).exists())
        self.assertEqual(self.stock(self.producto, self.matriz), 0)
        self.assertFalse(CompraReparto.objects.exists())

    def test_vista_rechaza_sucursal_de_otro_grupo(self):
        self.entrar(self.dueno, self.matriz)
        self.post_compra(cantidad=5, reparto=[(self.producto, self.suc_ajena, 1)])
        self.assertFalse(Compra.objects.filter(estado=Compra.Estado.CONFIRMADA).exists())
        self.assertFalse(TransferenciaInventario.objects.exists())

    def test_vista_rechaza_producto_ajeno_a_la_compra(self):
        self.entrar(self.dueno, self.matriz)
        self.post_compra(cantidad=5, reparto=[(self.otro, self.bogota, 1)])
        self.assertFalse(Compra.objects.filter(estado=Compra.Estado.CONFIRMADA).exists())

    def test_usuario_de_compras_no_admin_no_puede_repartir_ni_ve_la_seccion(self):
        self.entrar(self.comprador, self.matriz)
        resp = self.client.get(reverse('purchases:purchase_create'))
        self.assertNotContains(resp, 'datosReparto')
        self.post_compra(cantidad=5, reparto=[(self.producto, self.bogota, 1)])
        self.assertFalse(Compra.objects.filter(estado=Compra.Estado.CONFIRMADA).exists())
        self.assertFalse(TransferenciaInventario.objects.exists())

    def test_usuario_sin_permiso_que_edita_borrador_no_borra_el_reparto(self):
        compra = self.borrador(10, 1000)
        CompraReparto.objects.create(compra=compra, producto=self.producto, empresa_destino=self.bogota, cantidad=3)
        self.entrar(self.comprador, self.matriz)
        self.client.post(reverse('purchases:purchase_edit', args=[compra.pk]), {
            'proveedor': self.proveedor.pk, 'forma_pago': 'credito', 'descuento_porcentaje': '0',
            'iva_porcentaje': '0', 'accion': 'borrador', 'producto_id': [self.producto.pk],
            'cantidad': [10], 'costo_unitario': ['1000'], 'descuento_item': ['0'],
        })
        self.assertEqual(compra.repartos.count(), 1)

    def test_sucursal_no_ve_la_seccion_de_reparto(self):
        self.entrar(self.admin_bogota, self.bogota)
        resp = self.client.get(reverse('purchases:purchase_create'))
        self.assertNotContains(resp, 'datosReparto')

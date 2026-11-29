"""Bodegas: administración, existencias por bodega, ajustes/traslados por
bodega y su integración con compras y ventas.

Ejecutar con: python manage.py test inventory.tests_bodegas

Invariante que se verifica en casi todas las pruebas: la suma de las
existencias por bodega de un producto es siempre igual a su stock total en la
empresa (`ProductoEmpresa.stock`), y ninguna existencia queda negativa.
"""

from django.db.models import Sum
from django.urls import reverse

from inventory import bodegas as srv
from inventory import services
from inventory.models import (
    Bodega, ExistenciaBodega, MovimientoInventario as M, ProductoEmpresa, RegistroInmutableError, TrasladoBodega,
)
from inventory.tests_ajustes import Base
from platform_admin.models import EmpresaModulo
from providers.models import Proveedor
from purchases import services as compras
from purchases.models import Compra, ItemCompra
from sales.models import Sale

from cashregister.denominations import DENOMINACIONES
from cashregister.models import CashSession
from clients.models import Client
from company.models import Company


class BodegaBase(Base):

    def setUp(self):
        super().setUp()
        self.principal = srv.principal_de(self.matriz)
        self.secundaria = srv.crear_bodega(self.matriz, self.dueno, 'Bodega Norte', codigo='NORTE')
        srv.conciliar_empresa(self.matriz)       # lo que hacen las pantallas y la migración inicial

    def en(self, bodega, producto=None, empresa=None):
        f = ExistenciaBodega.objects.filter(bodega=bodega, producto=producto or self.producto).first()
        return f.stock if f else 0

    def cuadra(self, empresa=None, producto=None):
        """Invariante: suma por bodega == stock total, sin negativos."""
        empresa, producto = empresa or self.matriz, producto or self.producto
        total = ProductoEmpresa.objects.get(empresa=empresa, producto=producto).stock
        filas = ExistenciaBodega.objects.filter(empresa=empresa, producto=producto)
        self.assertEqual(filas.aggregate(s=Sum('stock'))['s'] or 0, total)
        self.assertFalse(filas.filter(stock__lt=0).exists())

    def mover(self, origen, destino, cantidad, **kw):
        return srv.trasladar_entre_bodegas(self.matriz, self.dueno, self.producto, origen, destino, cantidad, **kw)

    def ajustar_en(self, bodega, tipo, cantidad, motivo='otro', **kw):
        kw.setdefault('observaciones', 'prueba')
        return services.crear_ajuste(self.matriz, self.dueno, self.producto, tipo, cantidad, motivo, bodega=bodega, **kw)


class AdministracionTests(BodegaBase):

    def test_la_primera_bodega_es_la_principal_y_el_stock_existente_queda_en_ella(self):
        self.assertTrue(self.principal.es_principal)
        self.assertFalse(self.secundaria.es_principal)
        services.crear_ajuste(self.matriz, self.dueno, self.producto, 'aumento', 1, 'sobrante')
        self.assertEqual(self.en(self.principal), 11)      # los 10 iniciales + 1
        self.cuadra()

    def test_nombre_y_codigo_unicos_por_empresa_pero_repetibles_entre_empresas(self):
        with self.assertRaises(ValueError):
            srv.crear_bodega(self.matriz, self.dueno, 'bodega norte')
        with self.assertRaises(ValueError):
            srv.crear_bodega(self.matriz, self.dueno, 'Otra', codigo='norte')
        with self.assertRaises(ValueError):
            srv.crear_bodega(self.matriz, self.dueno, '   ')
        b = srv.crear_bodega(self.sucursal, self.dueno, 'Bodega Norte', codigo='NORTE')   # otra empresa: sí
        self.assertEqual(b.empresa, self.sucursal)
        self.assertTrue(b.es_principal)                    # primera de su empresa

    def test_codigo_automatico_y_edicion(self):
        b = srv.crear_bodega(self.matriz, self.dueno, 'Vitrina')
        self.assertTrue(b.codigo)
        srv.editar_bodega(b, nombre='Vitrina 2', direccion='Piso 1')
        b.refresh_from_db()
        self.assertEqual((b.nombre, b.direccion), ('Vitrina 2', 'Piso 1'))
        with self.assertRaises(ValueError):
            srv.editar_bodega(b, nombre='Bodega Norte')

    def test_solo_una_principal_por_empresa(self):
        srv.establecer_principal(self.secundaria)
        self.principal.refresh_from_db()
        self.assertEqual((self.principal.es_principal, Bodega.objects.get(pk=self.secundaria.pk).es_principal), (False, True))
        self.assertEqual(Bodega.objects.filter(empresa=self.matriz, es_principal=True).count(), 1)
        # cambiar la principal no mueve existencias
        self.cuadra()

    def test_desactivar_reglas(self):
        with self.assertRaises(ValueError):                 # la principal no
            srv.desactivar_bodega(self.principal)
        self.mover(self.principal, self.secundaria, 3)
        with self.assertRaises(ValueError):                 # con unidades no
            srv.desactivar_bodega(self.secundaria)
        self.mover(self.secundaria, self.principal, 3)
        srv.desactivar_bodega(self.secundaria)              # vacía: sí
        self.secundaria.refresh_from_db()
        self.assertFalse(self.secundaria.activa)
        with self.assertRaises(ValueError):                 # desactivada no puede ser principal
            srv.establecer_principal(self.secundaria)
        with self.assertRaises(ValueError):                 # ni recibir traslados
            self.mover(self.principal, self.secundaria, 1)
        with self.assertRaises(ValueError):                 # ni ajustes
            self.ajustar_en(self.secundaria, 'aumento', 1, 'sobrante')
        srv.reactivar_bodega(self.secundaria)
        self.secundaria.refresh_from_db()
        self.assertTrue(self.secundaria.activa)

    def test_asignar_y_quitar_producto(self):
        f, creada = srv.asignar_producto(self.secundaria, self.producto)
        self.assertEqual((creada, f.stock), (True, 0))
        _, creada = srv.asignar_producto(self.secundaria, self.producto)     # sin duplicar
        self.assertFalse(creada)
        self.assertEqual(ExistenciaBodega.objects.filter(bodega=self.secundaria, producto=self.producto).count(), 1)
        with self.assertRaises(ValueError):                 # producto que la empresa no maneja
            srv.asignar_producto(self.secundaria, self.prod_ajeno)
        self.mover(self.principal, self.secundaria, 2)
        with self.assertRaises(ValueError):                 # con unidades no se quita
            srv.quitar_producto(self.secundaria, self.producto)
        self.mover(self.secundaria, self.principal, 2)
        self.assertTrue(srv.quitar_producto(self.secundaria, self.producto))
        self.cuadra()

    def test_descuadre_heredado_se_autocorrige_en_la_principal(self):
        ProductoEmpresa.objects.filter(empresa=self.matriz, producto=self.producto).update(stock=25)   # flujo antiguo
        srv.conciliar_empresa(self.matriz)
        self.assertEqual(self.en(self.principal), 25)
        self.cuadra()
        ProductoEmpresa.objects.filter(empresa=self.matriz, producto=self.producto).update(stock=20)
        srv.conciliar_empresa(self.matriz)
        self.cuadra()

    def test_cada_sucursal_tiene_su_principal_y_su_stock(self):
        p2 = srv.principal_de(self.sucursal)
        self.assertNotEqual(p2.pk, self.principal.pk)
        srv.conciliar_empresa(self.sucursal)
        self.assertEqual(self.en(p2), 5)
        self.cuadra(self.sucursal)
        with self.assertRaises(ValueError):                 # no se traslada entre empresas por aquí
            srv.trasladar_entre_bodegas(self.matriz, self.dueno, self.producto, self.principal, p2, 1)
        self.assertEqual(self.stock(self.sucursal), 5)


class AjustesPorBodegaTests(BodegaBase):

    def test_entrada_y_salida_afectan_solo_la_bodega_elegida(self):
        a, _ = self.ajustar_en(self.secundaria, 'entrada', 6, 'saldo_inicial', costo_unitario='1000')
        self.assertEqual((a.bodega, a.stock_anterior, a.stock_posterior), (self.secundaria, 0, 6))
        self.assertEqual((self.en(self.principal), self.en(self.secundaria), self.stock()), (10, 6, 16))
        m = M.objects.get(ajuste=a)
        self.assertEqual((m.bodega, m.bodega_stock_anterior, m.bodega_stock_posterior, m.stock_anterior, m.stock_posterior),
                         (self.secundaria, 0, 6, 10, 16))
        self.ajustar_en(self.secundaria, 'salida', 4, 'dano')
        self.assertEqual((self.en(self.secundaria), self.stock()), (2, 12))
        self.cuadra()

    def test_salida_no_puede_dejar_la_bodega_en_negativo_aunque_la_empresa_tenga_stock(self):
        with self.assertRaises(ValueError):
            self.ajustar_en(self.secundaria, 'salida', 1, 'dano')      # 10 en la principal, 0 en Norte
        self.assertEqual((self.en(self.principal), self.stock(), A_count()), (10, 10, 0))
        self.cuadra()

    def test_correccion_es_el_stock_real_de_la_bodega(self):
        self.mover(self.principal, self.secundaria, 4)                  # principal 6, norte 4
        a, _ = self.ajustar_en(self.secundaria, 'correccion', 7, 'conteo')
        self.assertEqual((a.stock_anterior, a.stock_posterior), (4, 7))
        self.assertEqual((self.en(self.principal), self.en(self.secundaria), self.stock()), (6, 7, 13))
        self.ajustar_en(self.secundaria, 'correccion', 0, 'conteo')
        self.assertEqual((self.en(self.secundaria), self.stock()), (0, 6))
        self.cuadra()

    def test_sin_bodega_usa_la_principal(self):
        a, _ = services.crear_ajuste(self.matriz, self.dueno, self.producto, 'aumento', 2, 'sobrante')
        self.assertEqual(a.bodega, self.principal)

    def test_bodega_de_otra_empresa_se_rechaza(self):
        ajena = srv.crear_bodega(self.ajena, self.admin_ajena, 'Ajena')
        with self.assertRaises(ValueError):
            self.ajustar_en(ajena, 'aumento', 1, 'sobrante')
        self.cuadra()

    def test_el_costo_promedio_usa_el_total_de_la_empresa(self):
        self.mover(self.principal, self.secundaria, 5)                  # 5 y 5, costo 1000
        self.ajustar_en(self.secundaria, 'entrada', 10, 'saldo_inicial', costo_unitario='2000')
        pe = ProductoEmpresa.objects.get(empresa=self.matriz, producto=self.producto)
        self.assertEqual(str(pe.costo_promedio), '1500.00')             # (10*1000 + 10*2000) / 20


def A_count():
    from inventory.models import AjusteInventario
    return AjusteInventario.objects.count()


class TrasladoTests(BodegaBase):

    def test_traslado_mueve_existencias_sin_cambiar_el_total(self):
        t, creado = self.mover(self.principal, self.secundaria, 4, observaciones='Reposición')
        self.assertTrue(creado)
        self.assertEqual((t.codigo, t.numero), ('TB-00001', 1))
        self.assertEqual((self.en(self.principal), self.en(self.secundaria), self.stock()), (6, 4, 10))
        sal, ent = M.objects.get(clave=f'tbod:{t.pk}:salida'), M.objects.get(clave=f'tbod:{t.pk}:entrada')
        self.assertEqual((sal.cantidad, sal.bodega, sal.bodega_stock_anterior, sal.bodega_stock_posterior), (-4, self.principal, 10, 6))
        self.assertEqual((ent.cantidad, ent.bodega, ent.bodega_stock_anterior, ent.bodega_stock_posterior), (4, self.secundaria, 0, 4))
        self.assertEqual((sal.origen, sal.usuario, sal.documento), ('traslado_bodega', self.dueno, 'TB-00001'))
        self.assertEqual((sal.stock_anterior, sal.stock_posterior), (10, 10))
        self.cuadra()

    def test_validaciones_sin_dejar_nada_a_medias(self):
        casos = [
            (self.principal, self.secundaria, 11),     # más de lo que hay
            (self.secundaria, self.principal, 1),      # origen sin stock
            (self.principal, self.principal, 1),       # misma bodega
            (self.principal, self.secundaria, 0),
            (self.principal, self.secundaria, -2),
            (self.principal, self.secundaria, 'x'),
        ]
        for o, d, n in casos:
            with self.assertRaises(ValueError, msg=(o, d, n)):
                self.mover(o, d, n)
        self.assertEqual((TrasladoBodega.objects.count(), M.objects.count(), self.en(self.principal), self.en(self.secundaria)),
                         (0, 0, 10, 0))
        self.cuadra()

    def test_mismo_envio_no_se_repite(self):
        t1, c1 = self.mover(self.principal, self.secundaria, 2, referencia='tok')
        t2, c2 = self.mover(self.principal, self.secundaria, 2, referencia='tok')
        self.assertEqual((c1, c2, t1.pk), (True, False, t2.pk))
        self.assertEqual((self.en(self.secundaria), M.objects.count()), (2, 2))

    def test_producto_inexistente_en_la_empresa_o_bodega_ajena(self):
        with self.assertRaises(ValueError):
            srv.trasladar_entre_bodegas(self.matriz, self.dueno, self.prod_ajeno, self.principal, self.secundaria, 1)
        ajena = srv.crear_bodega(self.ajena, self.admin_ajena, 'Ajena')
        with self.assertRaises(ValueError):
            self.mover(self.principal, ajena, 1)

    def test_traslados_consecutivos_y_registro_inmutable(self):
        self.mover(self.principal, self.secundaria, 1)
        t, _ = self.mover(self.principal, self.secundaria, 1)
        self.assertEqual(t.numero, 2)
        t.cantidad = 99
        with self.assertRaises(RegistroInmutableError):
            t.save()
        with self.assertRaises(RegistroInmutableError):
            t.delete()
        with self.assertRaises(RegistroInmutableError):
            TrasladoBodega.objects.all().update(cantidad=1)

    def test_el_total_por_empresa_sigue_cuadrando_con_el_historial(self):
        self.mover(self.principal, self.secundaria, 3)
        self.ajustar_en(self.secundaria, 'aumento', 2, 'sobrante')
        self.ajustar_en(self.principal, 'salida', 1, 'dano')
        neto = sum(M.objects.filter(empresa=self.matriz).values_list('cantidad', flat=True))
        self.assertEqual(10 + neto, self.stock())
        self.cuadra()


class IntegracionTests(BodegaBase):

    def test_compra_entra_a_la_bodega_elegida_y_a_la_principal_por_defecto(self):
        prov = Proveedor.objects.create(empresa=self.matriz, razon_social='Prov', nit='800111222-1')

        def comprar(bodega):
            c = Compra.objects.create(empresa=self.matriz, proveedor=prov, creado_por=self.dueno,
                                      forma_pago=Compra.FormaPago.CREDITO, bodega=bodega)
            ItemCompra.objects.create(compra=c, producto=self.producto, cantidad=5, costo_unitario=1200)
            c.recalcular()
            compras.confirmar_compra(c, usuario=self.dueno)
            return c

        c1 = comprar(self.secundaria)
        self.assertEqual((self.en(self.secundaria), self.en(self.principal), self.stock()), (5, 10, 15))
        m = M.objects.get(origen='compra', documento=c1.numero)
        self.assertEqual((m.bodega, m.cantidad, m.bodega_stock_anterior, m.bodega_stock_posterior), (self.secundaria, 5, 0, 5))
        comprar(None)
        self.assertEqual((self.en(self.principal), self.stock()), (15, 20))
        self.cuadra()

    def test_compra_a_bodega_desactivada_falla_sin_efectos(self):
        prov = Proveedor.objects.create(empresa=self.matriz, razon_social='Prov', nit='800111222-1')
        c = Compra.objects.create(empresa=self.matriz, proveedor=prov, creado_por=self.dueno,
                                  forma_pago=Compra.FormaPago.CREDITO, bodega=self.secundaria)
        ItemCompra.objects.create(compra=c, producto=self.producto, cantidad=5, costo_unitario=1200)
        c.recalcular()
        srv.desactivar_bodega(self.secundaria)
        with self.assertRaises(ValueError):
            compras.confirmar_compra(c, usuario=self.dueno)
        c.refresh_from_db()
        self.assertEqual((c.estado, self.stock(), M.objects.count()), (Compra.Estado.BORRADOR, 10, 0))
        self.cuadra()

    def test_ajuste_traslado_a_sucursal_usa_la_principal_de_cada_empresa(self):
        self.mover(self.principal, self.secundaria, 6)                  # principal 4, norte 6
        t = services.solicitar_traslado(self.producto, self.matriz, self.sucursal, 3, self.dueno)
        services.confirmar_recepcion(t, self.dueno, self.sucursal)
        # la salida toma primero de la principal; la entrada llega a la principal de la sucursal
        self.assertEqual((self.en(self.principal), self.en(self.secundaria), self.stock(self.matriz)), (1, 6, 7))
        self.assertEqual(self.stock(self.sucursal), 8)
        self.cuadra()
        self.cuadra(self.sucursal)


class VentasTests(BodegaBase):

    def setUp(self):
        super().setUp()
        self.company = Company.para_empresa(self.matriz)
        self.efectivo = self.company.metodos_pago.create(nombre='Efectivo', codigo='efectivo', afecta_caja=True)
        self.cliente = Client.objects.create(empresa=self.matriz, nombre='Ana', apellido='Pérez', documento='1010')
        CashSession.objects.create(empresa=self.matriz, usuario=self.dueno, saldo_inicial=0,
                                   apertura_denominaciones={str(d): 0 for d in DENOMINACIONES})
        self.entrar(self.dueno)

    def vender(self, cantidad):
        return self.client.post(reverse('sales:sale_create'), {
            'origen': 'pos', 'cliente': self.cliente.pk, 'descuento_porcentaje': '0',
            'producto_id': [self.producto.pk], 'cantidad': [cantidad], 'precio_unitario': ['2000'],
            'descuento_item': ['0'], 'pago_metodo': [self.efectivo.pk], 'pago_valor': [str(2000 * cantidad)],
        })

    def test_venta_sale_de_la_principal_y_completa_con_otras_bodegas(self):
        self.mover(self.principal, self.secundaria, 7)                  # principal 3, norte 7
        self.assertEqual(self.vender(5).status_code, 302)
        self.assertEqual((self.en(self.principal), self.en(self.secundaria), self.stock()), (0, 5, 5))
        movs = M.objects.filter(origen='venta').order_by('id')
        self.assertEqual([(m.bodega, m.cantidad) for m in movs], [(self.principal, -3), (self.secundaria, -2)])
        self.assertEqual(sum(m.cantidad for m in movs), -5)
        self.cuadra()

    def test_venta_con_todo_en_la_principal_deja_un_solo_movimiento(self):
        self.vender(2)
        self.assertEqual((M.objects.filter(origen='venta').count(), self.en(self.principal)), (1, 8))

    def test_anulacion_regresa_a_la_principal_sin_duplicar(self):
        self.mover(self.principal, self.secundaria, 7)
        self.vender(5)
        venta = Sale.objects.get()
        url = reverse('sales:sale_void', args=[venta.pk])
        self.client.post(url, {'motivo': 'Anulación de prueba', 'confirmar': 'on'})
        self.client.post(url, {'motivo': 'Anulación de prueba', 'confirmar': 'on'})                                           # segunda anulación: nada
        self.assertEqual((self.stock(), self.en(self.principal) + self.en(self.secundaria)), (10, 10))
        self.assertEqual(M.objects.filter(origen='anulacion_venta').aggregate(s=Sum('cantidad'))['s'], 5)
        self.cuadra()

    def test_no_se_vende_mas_de_lo_que_hay(self):
        self.vender(11)
        self.assertEqual((Sale.objects.count(), self.stock()), (0, 10))
        self.cuadra()


class VistasTests(BodegaBase):

    def post(self, ruta, *args, **datos):
        return self.client.post(reverse(f'inventory:{ruta}', args=args), datos)

    def test_flujo_completo_por_las_vistas(self):
        self.entrar(self.bodega)                                         # rol inventario
        r = self.post('bodega_create', nombre='Vitrina', codigo='VIT', direccion='Piso 1')
        b = Bodega.objects.get(nombre='Vitrina')
        self.assertRedirects(r, reverse('inventory:bodega_detail', args=[b.pk]))
        self.post('bodega_asignar', b.pk, producto_id=self.producto.pk)
        self.assertTrue(ExistenciaBodega.objects.filter(bodega=b, producto=self.producto).exists())
        self.post('bodega_trasladar', producto_id=self.producto.pk, origen=self.principal.pk, destino=b.pk,
                  cantidad='3', observaciones='x', referencia='r1')
        self.assertEqual((self.en(b), self.en(self.principal)), (3, 7))
        self.post('bodega_trasladar', producto_id=self.producto.pk, origen=self.principal.pk, destino=b.pk,
                  cantidad='3', observaciones='x', referencia='r1')      # doble envío
        self.assertEqual(self.en(b), 3)
        self.post('bodega_principal', b.pk)
        self.assertTrue(Bodega.objects.get(pk=b.pk).es_principal)
        self.post('bodega_toggle', self.principal.pk)                     # ya no es principal pero tiene stock
        self.assertTrue(Bodega.objects.get(pk=self.principal.pk).activa)
        self.cuadra()
        for nombre, args in (('bodega_list', ()), ('bodega_detail', (b.pk,)), ('existencia_list', ()),
                             ('traslado_bodega_list', ()), ('bodega_trasladar', ()), ('bodega_create', ()),
                             ('bodega_edit', (b.pk,)), ('movimiento_list', ()), ('ajuste_create', ())):
            self.assertEqual(self.client.get(reverse(f'inventory:{nombre}', args=args)).status_code, 200, nombre)
        self.assertContains(self.client.get(reverse('inventory:traslado_bodega_list')), 'TB-00001')
        self.assertContains(self.client.get(reverse('inventory:movimiento_list') + f'?bodega={b.pk}'), 'Vitrina')
        self.assertContains(self.client.get(reverse('inventory:existencia_list') + f'?bodega={b.pk}'), 'Cable HDMI')

    def test_ajuste_por_vista_con_bodega(self):
        self.entrar(self.bodega)
        self.post('ajuste_create', producto_id=self.producto.pk, tipo='aumento', cantidad='4', motivo='sobrante',
                  observaciones='', referencia='t1', bodega_id=self.secundaria.pk)
        self.assertEqual((self.en(self.secundaria), self.stock()), (4, 14))
        r = self.post('ajuste_create', producto_id=self.producto.pk, tipo='salida', cantidad='5', motivo='dano',
                      observaciones='', referencia='t2', bodega_id=self.secundaria.pk)
        self.assertContains(r, 'Stock insuficiente en la bodega')
        self.assertEqual((self.en(self.secundaria), self.stock()), (4, 14))
        self.cuadra()

    def test_acciones_que_cambian_datos_solo_por_post(self):
        self.entrar(self.bodega)
        for nombre in ('bodega_principal', 'bodega_toggle', 'bodega_asignar', 'bodega_quitar'):
            self.assertEqual(self.client.get(reverse(f'inventory:{nombre}', args=[self.secundaria.pk])).status_code, 405, nombre)

    def test_permisos_por_rol(self):
        self.entrar(self.vendedor)
        for nombre in ('bodega_list', 'bodega_create', 'existencia_list', 'bodega_trasladar', 'traslado_bodega_list'):
            self.assertIn(self.client.get(reverse(f'inventory:{nombre}')).status_code, (302, 403), nombre)
        self.post('bodega_create', nombre='Intrusa')
        self.assertFalse(Bodega.objects.filter(nombre='Intrusa').exists())
        self.entrar(self.gerente)                                        # consulta pero no administra
        self.assertEqual(self.client.get(reverse('inventory:bodega_list')).status_code, 200)
        self.assertEqual(self.client.get(reverse('inventory:existencia_list')).status_code, 200)
        self.assertNotEqual(self.client.get(reverse('inventory:bodega_create')).status_code, 200)
        self.post('bodega_toggle', self.secundaria.pk)
        self.post('bodega_trasladar', producto_id=self.producto.pk, origen=self.principal.pk,
                  destino=self.secundaria.pk, cantidad='1')
        self.assertEqual((Bodega.objects.get(pk=self.secundaria.pk).activa, TrasladoBodega.objects.count()), (True, 0))

    def test_aislamiento_multiempresa(self):
        ajena = srv.crear_bodega(self.ajena, self.admin_ajena, 'Bodega ajena')
        self.entrar(self.dueno)
        for nombre in ('bodega_detail', 'bodega_edit'):
            self.assertEqual(self.client.get(reverse(f'inventory:{nombre}', args=[ajena.pk])).status_code, 404)
        for nombre in ('bodega_principal', 'bodega_toggle', 'bodega_asignar', 'bodega_quitar'):
            self.assertEqual(self.post(nombre, ajena.pk).status_code, 404, nombre)
        self.assertNotContains(self.client.get(reverse('inventory:bodega_list') + '?estado=todas'), 'Bodega ajena')
        r = self.post('bodega_trasladar', producto_id=self.producto.pk, origen=self.principal.pk, destino=ajena.pk, cantidad='1')
        self.assertEqual((r.status_code, TrasladoBodega.objects.count()), (200, 0))
        self.entrar(self.admin_ajena)
        self.assertNotContains(self.client.get(reverse('inventory:bodega_list') + '?estado=todas'), 'Bodega Norte')
        self.assertEqual(self.client.get(reverse('inventory:bodega_detail', args=[self.secundaria.pk])).status_code, 404)

    def test_modulo_inventario_desactivado_bloquea(self):
        EmpresaModulo.objects.filter(empresa=self.matriz, modulo__codigo='inventario').update(activo=False)
        self.entrar(self.dueno)
        self.assertNotEqual(self.client.get(reverse('inventory:bodega_list')).status_code, 200)
        self.post('bodega_create', nombre='X')
        self.assertFalse(Bodega.objects.filter(nombre='X').exists())

    def test_menu_enlaza_a_bodegas(self):
        self.entrar(self.dueno)
        html = self.client.get(reverse('inventory:bodega_list')).content.decode()
        self.assertIn(reverse('inventory:bodega_list'), html)
        self.assertNotIn("/en-desarrollo/bodegas", html)

    def test_busqueda_de_productos_devuelve_stock_por_bodega(self):
        self.entrar(self.bodega)
        self.mover(self.principal, self.secundaria, 3)
        r = self.client.get(reverse('inventory:ajuste_producto_search') + '?q=hdmi').json()['resultados'][0]
        self.assertEqual((r['stock'], r['por_bodega'][str(self.principal.pk)], r['por_bodega'][str(self.secundaria.pk)]), (10, 7, 3))

"""Ajustes de inventario + historial de movimientos (kardex).

Ejecutar con: python manage.py test inventory.tests_ajustes

Se prueba el servicio, las vistas reales (permisos, multiempresa, doble envío)
y la integración con compras, ventas, anulaciones, traslados, conteo y
edición de productos.
"""

from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from cashregister.denominations import DENOMINACIONES
from cashregister.models import CashSession
from clients.models import Client
from company.models import Company
from inventory import services
from inventory.models import (
    AjusteInventario as A, Category, MovimientoInventario as M, Product, ProductoEmpresa,
    RegistroInmutableError,
)
from platform_admin.models import EmpresaModulo, Modulo
from providers.models import Proveedor
from purchases import services as compras
from purchases.models import Compra, ItemCompra
from sales.models import Sale
from tenants.models import Empresa

User = get_user_model()


class Base(TestCase):

    def setUp(self):
        self.matriz = Empresa.objects.create(nombre_comercial='Matriz', nit='900700700-1', es_principal=True, estado='activa')
        self.sucursal = Empresa.objects.create(nombre_comercial='Sucursal', nit='900700700-2', empresa_principal=self.matriz, estado='activa')
        self.ajena = Empresa.objects.create(nombre_comercial='Ajena', nit='900800800-1', estado='activa')
        for e in (self.matriz, self.sucursal, self.ajena):
            for codigo in ('inventario', 'ventas', 'clientes', 'caja', 'compras'):
                m, _ = Modulo.objects.get_or_create(codigo=codigo, defaults={'nombre': codigo.title()})
                EmpresaModulo.objects.update_or_create(empresa=e, modulo=m, defaults={'activo': True})

        mk = lambda u, role, emp: User.objects.create_user(username=u, password='x', role=role, empresa=emp, email=f'{u}@x.com')
        self.dueno = mk('dueno', 'admin', self.matriz)
        self.bodega = mk('bodega', 'inventario', self.matriz)
        self.gerente = mk('gerente', 'gerente', self.matriz)
        self.vendedor = mk('vendedor', 'vendedor', self.matriz)
        self.admin_ajena = mk('admajena', 'admin', self.ajena)

        cat = Category.objects.create(empresa=self.matriz, nombre='General')
        self.producto = Product.objects.create(
            empresa=self.matriz, codigo='P1', nombre='Cable HDMI', categoria=cat, precio_compra=1000, precio_venta=2000)
        ProductoEmpresa.objects.create(producto=self.producto, empresa=self.matriz, stock=10, costo_promedio=1000,
                                       precio_compra=1000, precio_venta=2000)
        ProductoEmpresa.objects.create(producto=self.producto, empresa=self.sucursal, stock=5, costo_promedio=900)

        cat_a = Category.objects.create(empresa=self.ajena, nombre='General')
        self.prod_ajeno = Product.objects.create(
            empresa=self.ajena, codigo='X1', nombre='Producto ajeno', categoria=cat_a, precio_compra=1, precio_venta=2)
        ProductoEmpresa.objects.create(producto=self.prod_ajeno, empresa=self.ajena, stock=7)

    def stock(self, empresa=None, producto=None):
        return ProductoEmpresa.objects.get(producto=producto or self.producto, empresa=empresa or self.matriz).stock

    def entrar(self, usuario, empresa=None):
        self.client.force_login(usuario)
        s = self.client.session
        s['empresa_activa_id'] = (empresa or usuario.empresa).pk
        s.save()

    def ajustar(self, tipo, cantidad, motivo='otro', **kw):
        kw.setdefault('observaciones', 'prueba')
        return services.crear_ajuste(self.matriz, self.dueno, self.producto, tipo, cantidad, motivo, **kw)

    def post(self, **extra):
        datos = {'producto_id': self.producto.pk, 'tipo': 'aumento', 'cantidad': '3', 'motivo': 'sobrante',
                 'observaciones': '', 'referencia': 'tok-1'}
        datos.update(extra)
        return self.client.post(reverse('inventory:ajuste_create'), datos)


class AjusteServicioTests(Base):

    def test_entrada_suma_stock_recalcula_costo_y_registra_movimiento(self):
        a, creado = self.ajustar('entrada', 10, 'saldo_inicial', costo_unitario='2000')
        self.assertTrue(creado)
        self.assertEqual((a.stock_anterior, a.stock_posterior, a.numero, a.codigo), (10, 20, 1, 'AJ-00001'))
        self.assertEqual(self.stock(), 20)
        pe = ProductoEmpresa.objects.get(producto=self.producto, empresa=self.matriz)
        self.assertEqual(pe.costo_promedio, Decimal('1500.00'))   # (10*1000 + 10*2000) / 20
        self.assertEqual(pe.precio_compra, Decimal('1000.00'))    # el precio de compra no se toca
        m = M.objects.get()
        self.assertEqual((m.origen, m.cantidad, m.stock_anterior, m.stock_posterior), ('ajuste', 10, 10, 20))
        self.assertEqual((m.usuario, m.ajuste, m.documento, m.empresa), (self.dueno, a, 'AJ-00001', self.matriz))
        self.assertIsNotNone(m.fecha)
        self.assertIsNotNone(a.fecha)

    def test_salida_disminucion_aumento_y_correccion(self):
        self.ajustar('aumento', 5, 'sobrante')
        self.assertEqual(self.stock(), 15)
        self.ajustar('salida', 4, 'dano')
        self.assertEqual(self.stock(), 11)
        self.ajustar('disminucion', 1, 'perdida')
        self.assertEqual(self.stock(), 10)
        a, _ = self.ajustar('correccion', 7, 'conteo')
        self.assertEqual((a.stock_anterior, a.stock_posterior, a.diferencia), (10, 7, -3))
        self.assertEqual(self.stock(), 7)
        self.assertEqual(list(M.objects.order_by('id').values_list('cantidad', flat=True)), [5, -4, -1, -3])
        self.assertEqual(list(A.objects.order_by('id').values_list('numero', flat=True)), [1, 2, 3, 4])

    def test_aumento_y_salida_no_cambian_el_costo_promedio(self):
        self.ajustar('aumento', 5, 'sobrante')
        self.ajustar('salida', 2, 'dano')
        pe = ProductoEmpresa.objects.get(producto=self.producto, empresa=self.matriz)
        self.assertEqual(pe.costo_promedio, Decimal('1000.00'))

    def test_stock_insuficiente_no_cambia_nada(self):
        with self.assertRaises(ValueError):
            self.ajustar('salida', 11, 'dano')
        self.assertEqual(self.stock(), 10)
        self.assertEqual(A.objects.count() + M.objects.count(), 0)

    def test_correccion_al_mismo_valor_no_es_un_movimiento(self):
        with self.assertRaises(ValueError):
            self.ajustar('correccion', 10, 'conteo')
        self.assertEqual(M.objects.count(), 0)

    def test_correccion_a_cero_es_valida(self):
        a, _ = self.ajustar('correccion', 0, 'conteo')
        self.assertEqual(self.stock(), 0)

    def test_validaciones_de_entrada(self):
        with self.assertRaises(ValueError):
            self.ajustar('aumento', 0, 'sobrante')
        with self.assertRaises(ValueError):
            self.ajustar('aumento', -3, 'sobrante')
        with self.assertRaises(ValueError):
            self.ajustar('aumento', 'abc', 'sobrante')
        with self.assertRaises(ValueError):
            self.ajustar('inventado', 1, 'sobrante')
        with self.assertRaises(ValueError):
            self.ajustar('aumento', 1, 'inventado')
        with self.assertRaises(ValueError):                       # "Otro" exige observaciones
            self.ajustar('aumento', 1, 'otro', observaciones='  ')
        with self.assertRaises(ValueError):                       # motivo incoherente con el sentido
            self.ajustar('aumento', 1, 'dano')
        with self.assertRaises(ValueError):
            self.ajustar('salida', 1, 'sobrante')
        with self.assertRaises(ValueError):
            self.ajustar('entrada', 1, 'saldo_inicial', costo_unitario='-5')
        self.assertEqual((self.stock(), A.objects.count(), M.objects.count()), (10, 0, 0))

    def test_misma_referencia_no_duplica(self):
        a1, c1 = self.ajustar('aumento', 3, 'sobrante', referencia='abc')
        a2, c2 = self.ajustar('aumento', 3, 'sobrante', referencia='abc')
        self.assertEqual((c1, c2, a1.pk), (True, False, a2.pk))
        self.assertEqual((self.stock(), A.objects.count(), M.objects.count()), (13, 1, 1))

    def test_producto_no_habilitado_o_archivado(self):
        with self.assertRaises(ValueError):
            services.crear_ajuste(self.matriz, self.dueno, self.prod_ajeno, 'aumento', 1, 'sobrante')
        self.assertEqual(self.stock(self.ajena, self.prod_ajeno), 7)
        ProductoEmpresa.objects.filter(producto=self.producto, empresa=self.matriz).update(activo=False)
        with self.assertRaises(ValueError):
            self.ajustar('aumento', 1, 'sobrante')

    def test_conteo_abierto_bloquea_ajustes(self):
        services.iniciar_conteo(self.matriz, self.dueno)
        with self.assertRaises(ValueError):
            self.ajustar('aumento', 1, 'sobrante')
        self.assertEqual(self.stock(), 10)

    def test_cada_sucursal_tiene_su_propio_stock_y_numeracion(self):
        self.ajustar('aumento', 1, 'sobrante')
        a, _ = services.crear_ajuste(self.sucursal, self.dueno, self.producto, 'salida', 2, 'dano')
        self.assertEqual((self.stock(self.matriz), self.stock(self.sucursal)), (11, 3))
        self.assertEqual(a.numero, 1)   # consecutivo por empresa
        self.assertEqual((M.objects.filter(empresa=self.matriz).count(), M.objects.filter(empresa=self.sucursal).count()), (1, 1))


class InmutabilidadTests(Base):

    def test_ajuste_y_movimiento_no_se_editan_ni_se_borran(self):
        a, _ = self.ajustar('aumento', 3, 'sobrante')
        m = M.objects.get()
        a.observaciones = 'cambiado'
        m.cantidad = 99
        with self.assertRaises(RegistroInmutableError):
            a.save()
        with self.assertRaises(RegistroInmutableError):
            m.save()
        with self.assertRaises(RegistroInmutableError):
            a.delete()
        with self.assertRaises(RegistroInmutableError):
            m.delete()
        with self.assertRaises(RegistroInmutableError):
            M.objects.all().update(cantidad=0)
        with self.assertRaises(RegistroInmutableError):
            A.objects.all().delete()
        with self.assertRaises(RegistroInmutableError):
            M.objects.all().delete()
        m.refresh_from_db()
        a.refresh_from_db()
        self.assertEqual((m.cantidad, a.observaciones), (3, 'prueba'))

    def test_el_movimiento_duplicado_por_clave_se_ignora(self):
        pe = ProductoEmpresa.objects.get(producto=self.producto, empresa=self.matriz)
        m1 = services.registrar_movimiento_pe(pe, 1, 'venta', clave='venta:1')
        m2 = services.registrar_movimiento_pe(pe, 1, 'venta', clave='venta:1')
        self.assertEqual((m1.pk, M.objects.count()), (m2.pk, 1))


class AjusteVistasTests(Base):

    def test_flujo_completo_por_la_vista(self):
        self.entrar(self.bodega)
        r = self.post(tipo='aumento', cantidad='3', motivo='sobrante')
        a = A.objects.get()
        self.assertRedirects(r, reverse('inventory:ajuste_detail', args=[a.pk]))
        self.assertEqual((self.stock(), a.usuario), (13, self.bodega))
        self.assertContains(self.client.get(reverse('inventory:ajuste_list')), 'AJ-00001')
        self.assertContains(self.client.get(reverse('inventory:ajuste_detail', args=[a.pk])), 'Cable HDMI')
        self.assertContains(self.client.get(reverse('inventory:movimiento_list')), 'Ajuste de inventario')

    def test_doble_envio_del_formulario_no_duplica(self):
        self.entrar(self.bodega)
        self.post(referencia='mismo')
        self.post(referencia='mismo')
        self.assertEqual((A.objects.count(), M.objects.count(), self.stock()), (1, 1, 13))

    def test_error_muestra_mensaje_y_no_cambia_stock(self):
        self.entrar(self.bodega)
        r = self.post(tipo='salida', cantidad='99', motivo='dano')
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'Stock insuficiente')
        self.assertEqual((self.stock(), A.objects.count()), (10, 0))

    def test_no_se_puede_ajustar_producto_de_otra_empresa(self):
        self.entrar(self.bodega)
        r = self.post(producto_id=self.prod_ajeno.pk)
        self.assertEqual(r.status_code, 200)
        self.assertEqual((self.stock(self.ajena, self.prod_ajeno), A.objects.count()), (7, 0))

    def test_permisos_por_rol(self):
        self.entrar(self.vendedor)
        for nombre in ('ajuste_list', 'ajuste_create', 'movimiento_list'):
            self.assertIn(self.client.get(reverse(f'inventory:{nombre}')).status_code, (302, 403), nombre)
        self.assertEqual(self.post().status_code in (302, 403), True)
        self.assertEqual((A.objects.count(), self.stock()), (0, 10))
        # el gerente consulta pero no ajusta
        self.entrar(self.gerente)
        self.assertEqual(self.client.get(reverse('inventory:ajuste_list')).status_code, 200)
        self.assertEqual(self.client.get(reverse('inventory:movimiento_list')).status_code, 200)
        self.assertNotEqual(self.client.get(reverse('inventory:ajuste_create')).status_code, 200)
        self.post()
        self.assertEqual(A.objects.count(), 0)

    def test_aislamiento_multiempresa_en_consultas(self):
        a, _ = self.ajustar('aumento', 3, 'sobrante')
        services.crear_ajuste(self.ajena, self.admin_ajena, self.prod_ajeno, 'aumento', 1, 'sobrante')
        self.entrar(self.admin_ajena)
        r = self.client.get(reverse('inventory:ajuste_list'))
        self.assertContains(r, 'Producto ajeno')
        self.assertNotContains(r, 'Cable HDMI')
        self.assertEqual(self.client.get(reverse('inventory:ajuste_detail', args=[a.pk])).status_code, 404)
        r = self.client.get(reverse('inventory:movimiento_list'))
        self.assertNotContains(r, 'Cable HDMI')
        self.assertNotContains(self.client.get(reverse('inventory:ajuste_producto_search') + '?q=cable'), 'Cable')

    def test_busqueda_de_productos_y_filtros_de_historial(self):
        self.entrar(self.bodega)
        r = self.client.get(reverse('inventory:ajuste_producto_search') + '?q=hdmi')
        self.assertEqual(r.json()['resultados'][0]['stock'], 10)
        self.ajustar('aumento', 3, 'sobrante')
        self.ajustar('salida', 2, 'dano')
        url = reverse('inventory:movimiento_list')
        self.assertContains(self.client.get(url + '?sentido=salida'), '-2')
        self.assertNotContains(self.client.get(url + '?sentido=salida'), '+3')
        self.assertContains(self.client.get(url + f'?producto={self.producto.pk}&origen=ajuste'), 'AJ-00002')
        self.assertNotContains(self.client.get(url + '?q=zzzz'), 'AJ-0000')
        self.assertContains(self.client.get(reverse('inventory:ajuste_list') + '?tipo=salida'), 'AJ-00002')

    def test_modulo_inventario_desactivado_bloquea(self):
        EmpresaModulo.objects.filter(empresa=self.matriz, modulo__codigo='inventario').update(activo=False)
        self.entrar(self.dueno)
        self.assertNotEqual(self.client.get(reverse('inventory:ajuste_list')).status_code, 200)
        self.post()
        self.assertEqual(A.objects.count(), 0)

    def test_menu_enlaza_a_las_pantallas_reales(self):
        self.entrar(self.dueno)
        html = self.client.get(reverse('inventory:ajuste_list')).content.decode()
        self.assertIn(reverse('inventory:ajuste_list'), html)
        self.assertIn(reverse('inventory:movimiento_list'), html)
        self.assertNotIn('inventario-ajustes', html)


class IntegracionTests(Base):

    def test_compra_confirmada_registra_su_movimiento_una_sola_vez(self):
        prov = Proveedor.objects.create(empresa=self.matriz, razon_social='Prov', nit='800111222-1')
        compra = Compra.objects.create(empresa=self.matriz, proveedor=prov, creado_por=self.dueno,
                                       forma_pago=Compra.FormaPago.CREDITO)
        ItemCompra.objects.create(compra=compra, producto=self.producto, cantidad=5, costo_unitario=1200)
        compra.recalcular()
        compras.confirmar_compra(compra, usuario=self.dueno)
        m = M.objects.get(origen='compra')
        self.assertEqual((m.cantidad, m.stock_anterior, m.stock_posterior, m.documento), (5, 10, 15, compra.numero))
        with self.assertRaises(ValueError):                      # no se confirma dos veces
            compras.confirmar_compra(compra, usuario=self.dueno)
        self.assertEqual((M.objects.filter(origen='compra').count(), self.stock()), (1, 15))

    def test_reparto_y_traslados_dejan_historial_en_origen_y_destino(self):
        t = services.solicitar_traslado(self.producto, self.matriz, self.sucursal, 4, self.dueno)
        self.assertEqual(M.objects.get(origen='traslado_salida').cantidad, -4)
        services.confirmar_recepcion(t, self.dueno, self.sucursal)
        e = M.objects.get(origen='traslado_entrada')
        self.assertEqual((e.empresa, e.cantidad, e.stock_anterior, e.stock_posterior), (self.sucursal, 4, 5, 9))
        with self.assertRaises(ValueError):                      # segunda confirmación
            services.confirmar_recepcion(t, self.dueno, self.sucursal)
        self.assertEqual(M.objects.filter(origen='traslado_entrada').count(), 1)
        # rechazo: el stock vuelve al origen y queda registrado
        t2 = services.solicitar_traslado(self.producto, self.matriz, self.sucursal, 2, self.dueno)
        services.rechazar_recepcion(t2, self.dueno, self.sucursal, 'No era')
        self.assertEqual(M.objects.get(origen='traslado_reintegro').cantidad, 2)
        # cancelación
        t3 = services.solicitar_traslado(self.producto, self.matriz, self.sucursal, 1, self.dueno)
        services.cancelar_traslado(t3, self.dueno, self.matriz, 'Error')
        self.assertEqual(M.objects.filter(origen='traslado_reintegro').count(), 2)
        self.assertEqual((self.stock(self.matriz), self.stock(self.sucursal)), (6, 9))
        # el historial cuadra con el stock: suma de movimientos por empresa
        for emp, inicial in ((self.matriz, 10), (self.sucursal, 5)):
            neto = sum(M.objects.filter(empresa=emp).values_list('cantidad', flat=True))
            self.assertEqual(inicial + neto, self.stock(emp))

    def test_conteo_aprobado_registra_las_diferencias(self):
        c = services.iniciar_conteo(self.matriz, self.dueno)
        linea = c.lineas.get(producto=self.producto)
        linea.cantidad_contada = 8
        linea.save()
        services.aprobar_conteo(c, self.dueno, self.matriz)
        m = M.objects.get(origen='conteo')
        self.assertEqual((m.cantidad, m.stock_anterior, m.stock_posterior), (-2, 10, 8))
        with self.assertRaises(ValueError):
            services.aprobar_conteo(c, self.dueno, self.matriz)
        self.assertEqual(M.objects.filter(origen='conteo').count(), 1)

    def test_edicion_de_producto_con_cambio_de_stock_queda_en_historial(self):
        pe = ProductoEmpresa.objects.get(producto=self.producto, empresa=self.matriz)
        pe.stock = 12
        pe.save()
        services.registrar_movimiento_pe(pe, 2, 'producto', usuario=self.dueno)
        self.assertEqual(M.objects.get().stock_anterior, 10)


class VentasTests(Base):

    def setUp(self):
        super().setUp()
        self.company = Company.para_empresa(self.matriz)
        self.efectivo = self.company.metodos_pago.create(nombre='Efectivo', codigo='efectivo', afecta_caja=True)
        self.cliente = Client.objects.create(empresa=self.matriz, nombre='Ana', apellido='Pérez', documento='1010')
        CashSession.objects.create(
            empresa=self.matriz, usuario=self.dueno, saldo_inicial=0,
            apertura_denominaciones={str(d): 0 for d in DENOMINACIONES})
        self.entrar(self.dueno)

    def vender(self, cantidad=2):
        return self.client.post(reverse('sales:sale_create'), {
            'origen': 'pos', 'cliente': self.cliente.pk, 'descuento_porcentaje': '0',
            'producto_id': [self.producto.pk], 'cantidad': [cantidad], 'precio_unitario': ['2000'],
            'descuento_item': ['0'], 'pago_metodo': [self.efectivo.pk], 'pago_valor': [str(2000 * cantidad)],
        })

    def test_venta_y_anulacion_quedan_en_el_historial_sin_duplicarse(self):
        self.assertEqual(self.vender(2).status_code, 302)
        venta = Sale.objects.get()
        v = M.objects.get(origen='venta')
        self.assertEqual((v.cantidad, v.stock_anterior, v.stock_posterior, v.documento, v.usuario),
                         (-2, 10, 8, venta.numero, self.dueno))
        self.assertEqual(self.stock(), 8)

        url = reverse('sales:sale_void', args=[venta.pk])
        self.client.post(url, {'motivo': 'Anulación de prueba', 'confirmar': 'on'})
        self.client.post(url, {'motivo': 'Anulación de prueba', 'confirmar': 'on'})           # segunda anulación: no debe devolver stock otra vez
        a = M.objects.get(origen='anulacion_venta')
        self.assertEqual((a.cantidad, a.stock_posterior), (2, 10))
        self.assertEqual((self.stock(), M.objects.count()), (10, 2))

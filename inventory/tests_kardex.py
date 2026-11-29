"""Kardex de inventario: cálculo, integración con los módulos, filtros,
exportaciones, conciliación, duplicados, inmutabilidad y seguridad.

Ejecutar con: python manage.py test inventory.tests_kardex
"""

import io
from datetime import date
from decimal import Decimal

from django.db import connection
from django.urls import reverse

from cashregister.denominations import DENOMINACIONES
from cashregister.models import CashSession
from clients.models import Client
from company.models import Company
from inventory import bodegas, kardex, services
from inventory.models import (
    Bodega, MovimientoInventario as M, ProductoEmpresa, RegistroInmutableError,
)
from inventory.tests_ajustes import Base
from providers.models import Proveedor
from purchases import services as compras
from purchases.models import Compra, ItemCompra
from sales.models import Sale


def _sql(sql, params=()):
    """UPDATE directo: el historial es de solo inserción, así que los tests que
    necesitan fechas pasadas o filas 'antiguas' (sin costo guardado) lo simulan así."""
    with connection.cursor() as c:
        c.execute(sql, params)


class BaseKardex(Base):

    def setUp(self):
        super().setUp()
        self.company = Company.para_empresa(self.matriz)
        self.efectivo = self.company.metodos_pago.create(nombre='Efectivo', codigo='efectivo', afecta_caja=True)
        self.cliente = Client.objects.create(empresa=self.matriz, nombre='Ana', apellido='Pérez', documento='1010')
        CashSession.objects.create(
            empresa=self.matriz, usuario=self.dueno, saldo_inicial=0,
            apertura_denominaciones={str(d): 0 for d in DENOMINACIONES})
        self.entrar(self.dueno)
        self.prov = Proveedor.objects.create(empresa=self.matriz, razon_social='Prov', nit='800111222-1')

    # ---- flujos reales ----
    def comprar(self, cantidad, costo):
        compra = Compra.objects.create(empresa=self.matriz, proveedor=self.prov, creado_por=self.dueno,
                                       forma_pago=Compra.FormaPago.CREDITO)
        ItemCompra.objects.create(compra=compra, producto=self.producto, cantidad=cantidad, costo_unitario=costo)
        compra.recalcular()
        compras.confirmar_compra(compra, usuario=self.dueno)
        return compra

    def vender(self, cantidad=1):
        r = self.client.post(reverse('sales:sale_create'), {
            'origen': 'pos', 'cliente': self.cliente.pk, 'descuento_porcentaje': '0',
            'producto_id': [self.producto.pk], 'cantidad': [cantidad], 'precio_unitario': ['2000'],
            'descuento_item': ['0'], 'pago_metodo': [self.efectivo.pk], 'pago_valor': [str(2000 * cantidad)],
        })
        self.assertEqual(r.status_code, 302)
        return Sale.objects.order_by('-pk').first()

    def pe(self):
        return ProductoEmpresa.objects.get(producto=self.producto, empresa=self.matriz)

    def kardex(self, **kw):
        return kardex.construir(self.matriz, self.producto, **kw)

    def escenario_completo(self):
        """compra, venta, anulación, baja, devolución de cliente y traslado."""
        self.comprar(10, 2000)                                           # 10 -> 20, prom 1500
        venta = self.vender(5)                                           # 20 -> 15
        self.client.post(reverse('sales:sale_void', args=[venta.pk]), {'motivo': 'Anulación de prueba', 'confirmar': 'on'})    # 15 -> 20 (devolución)
        self.ajustar('salida', 2, 'dano')                                # 20 -> 18 (baja)
        self.ajustar('aumento', 1, 'devolucion_cliente')                 # 18 -> 19 (devolución)
        t = services.solicitar_traslado(self.producto, self.matriz, self.sucursal, 3, self.dueno)   # 19 -> 16
        return t


class CantidadesPorUnidadTests(BaseKardex):
    def test_compra_venta_y_kardex_con_fracciones(self):
        self.producto.unidad_medida = 'KG'
        self.producto.save(update_fields=['unidad_medida'])
        respuesta = self.client.post(reverse('purchases:purchase_create'), {
            'proveedor': self.prov.pk, 'forma_pago': 'credito', 'accion': 'confirmar',
            'descuento_porcentaje': '0', 'iva_porcentaje': '0', 'costos_incluyen_iva': '1',
            'producto_id': [self.producto.pk], 'cantidad': ['1.375'], 'costo_unitario': ['2000'],
            'descuento_item': ['0'],
        })
        self.assertEqual(respuesta.status_code, 302)
        compra = Compra.objects.get(empresa=self.matriz)
        self.assertEqual(compra.items.get().cantidad, Decimal('1.375'))
        resultado = self.client.get(reverse('purchases:product_search'), {'q': self.producto.codigo})
        entrada = next(p for p in resultado.json()['resultados'] if p['id'] == self.producto.pk)
        self.assertEqual((entrada['unidad_medida'], entrada['stock']), ('KG', 11.375))
        venta = self.vender(Decimal('0.625'))
        self.assertEqual(venta.items.get().cantidad, Decimal('0.625'))
        self.assertEqual(self.pe().stock, Decimal('10.750'))
        self.assertEqual(bodegas.stock_en_bodega(bodegas.principal_de(self.matriz), self.producto), Decimal('10.750'))
        self.assertEqual([fila.saldo_unidades for fila in self.kardex().filas],
                         [Decimal('11.375'), Decimal('10.750')])

    def test_und_rechaza_fracciones_en_compra_y_venta(self):
        respuesta = self.client.post(reverse('purchases:purchase_create'), {
            'proveedor': self.prov.pk, 'forma_pago': 'credito', 'accion': 'confirmar',
            'descuento_porcentaje': '0', 'iva_porcentaje': '0',
            'producto_id': [self.producto.pk], 'cantidad': ['0.625'], 'costo_unitario': ['2000'],
        })
        self.assertContains(respuesta, 'requieren una cantidad entera')
        self.assertFalse(Compra.objects.exists())
        respuesta = self.client.post(reverse('sales:sale_create'), {
            'origen': 'pos', 'cliente': self.cliente.pk, 'descuento_porcentaje': '0',
            'producto_id': [self.producto.pk], 'cantidad': ['0.625'], 'precio_unitario': ['2000'],
            'pago_metodo': [self.efectivo.pk], 'pago_valor': ['1250'],
        })
        self.assertContains(respuesta, 'requieren una cantidad entera')
        self.assertFalse(Sale.objects.exists())
        self.assertEqual(self.pe().stock, 10)


class CalculoKardexTests(BaseKardex):

    def test_flujo_completo_tipos_saldos_y_costo_promedio(self):
        self.escenario_completo()
        r = self.kardex()
        self.assertEqual([f.tipo for f in r.filas],
                         ['compra', 'venta', 'devolucion', 'baja', 'devolucion', 'traslado'])
        self.assertEqual([f.saldo_unidades for f in r.filas], [20, 15, 20, 18, 19, 16])
        self.assertEqual([f.entrada for f in r.filas], [10, 0, 5, 0, 1, 0])
        self.assertEqual([f.salida for f in r.filas], [0, 5, 0, 2, 0, 3])
        # costo promedio ponderado: (10*1000 + 10*2000) / 20 = 1500; el resto no lo mueve
        self.assertTrue(all(f.costo_promedio == Decimal('1500.00') for f in r.filas))
        self.assertEqual([f.saldo_valor for f in r.filas],
                         [Decimal(x) for x in ('30000.00', '22500.00', '30000.00', '27000.00', '28500.00', '24000.00')])
        # apertura = lo que había antes del primer movimiento: 10 u a 1000
        self.assertEqual((r.apertura_unidades, r.apertura_costo, r.apertura_valor),
                         (10, Decimal('1000.00'), Decimal('10000.00')))
        self.assertEqual((r.total_entradas, r.total_salidas), (16, 10))
        self.assertEqual(r.valor_entradas, Decimal('20000.00') + Decimal('7500.00') + Decimal('1500.00'))
        self.assertEqual((r.cierre_unidades, r.cierre_valor), (16, Decimal('24000.00')))

    def test_saldo_final_coincide_con_el_inventario_real(self):
        self.escenario_completo()
        pe = self.pe()
        c = kardex.conciliacion(self.matriz, self.producto, pe)
        self.assertEqual((c['estado'], c['cuadrado'], c['dif_unidades'], c['dif_valor']), ('ok', True, 0, Decimal('0.00')))
        self.assertEqual(c['unidades_kardex'], pe.stock)
        self.assertEqual(c['valor_kardex'], pe.stock * pe.costo_promedio)

    def test_documento_relacionado_y_detalle(self):
        compra = self.comprar(10, 2000)
        venta = self.vender(1)
        self.ajustar('salida', 1, 'dano')
        filas = self.kardex().filas
        self.assertEqual(filas[0].documento, compra.numero)
        self.assertEqual(filas[1].documento, venta.numero)
        self.assertEqual(filas[2].documento, 'AJ-00001')

    def test_costo_promedio_con_varias_compras(self):
        self.comprar(10, 2000)       # 20 u @ 1500
        self.comprar(20, 3000)       # (20*1500 + 20*... ) = (30000 + 60000) / 40 = 2250
        r = self.kardex()
        self.assertEqual(r.filas[-1].costo_promedio, Decimal('2250.00'))
        self.assertEqual(r.cierre_valor, Decimal('90000.00'))
        self.assertEqual(self.pe().costo_promedio, Decimal('2250.00'))

    def test_entradas_devoluciones_y_ventas_se_valoran_al_promedio_vigente(self):
        self.comprar(10, 2000)
        venta = self.vender(4)
        f = self.kardex().filas[1]
        self.assertEqual((f.salida, f.costo_unitario, f.valor_salida), (4, Decimal('1500.00'), Decimal('6000.00')))
        self.client.post(reverse('sales:sale_void', args=[venta.pk]), {'motivo': 'Anulación de prueba', 'confirmar': 'on'})
        d = self.kardex().filas[2]
        self.assertEqual((d.tipo, d.entrada, d.valor_entrada, d.costo_promedio), ('devolucion', 4, Decimal('6000.00'), Decimal('1500.00')))

    def test_movimientos_antiguos_sin_costo_guardado_se_reconstruyen_igual(self):
        self.vender(3)                       # primer movimiento: salida al promedio real (1000)
        self.comprar(10, 2000)               # (7*1000 + 10*2000) / 17
        _sql('UPDATE inventory_movimientoinventario SET costo_promedio_posterior = NULL')
        r = self.kardex()
        self.assertEqual(r.filas[-1].costo_promedio, self.pe().costo_promedio)
        self.assertEqual(r.cierre_valor, (self.pe().stock * self.pe().costo_promedio).quantize(Decimal('0.01')))
        self.assertEqual(r.apertura_unidades, 10)

    def test_salto_en_el_historial_se_senala(self):
        self.ajustar('aumento', 2, 'sobrante')                         # 10 -> 12
        ProductoEmpresa.objects.filter(pk=self.pe().pk).update(stock=20)   # un flujo ajeno cambia el stock sin movimiento
        self.ajustar('aumento', 1, 'sobrante')                         # 20 -> 21
        filas = self.kardex().filas
        self.assertEqual((filas[0].salto, filas[1].salto), (0, 8))
        self.assertEqual(self.kardex().saltos, 1)

    def test_producto_sin_movimientos(self):
        r = self.kardex()
        self.assertEqual((r.filas, r.cierre_unidades), ([], 0))
        c = kardex.conciliacion(self.matriz, self.producto)
        self.assertEqual(c['estado'], 'sin_historial')                 # tiene 10 u pero ningún movimiento


class FiltrosKardexTests(BaseKardex):

    def test_filtro_por_fecha_conserva_saldos_reales(self):
        self.escenario_completo()
        ids = list(M.objects.filter(empresa=self.matriz).order_by('id').values_list('id', flat=True))
        for i, pk in enumerate(ids, start=1):
            _sql('UPDATE inventory_movimientoinventario SET fecha = %s WHERE id = %s', [f'2026-0{i}-10 12:00:00', pk])
        r = self.kardex(desde=date(2026, 3, 1), hasta=date(2026, 5, 31))
        self.assertEqual([f.tipo for f in r.filas], ['devolucion', 'baja', 'devolucion'])
        # apertura del período = saldo tras la venta de febrero, no el inicio de la historia
        self.assertEqual((r.apertura_unidades, r.apertura_valor), (15, Decimal('22500.00')))
        self.assertEqual((r.cierre_unidades, r.cierre_valor), (19, Decimal('28500.00')))
        self.assertEqual((r.total_entradas, r.total_salidas), (6, 2))
        sin = self.kardex(desde=date(2027, 1, 1))
        self.assertEqual((sin.filas, sin.apertura_unidades, sin.cierre_unidades), ([], 16, 16))

    def test_filtro_por_tipo(self):
        self.escenario_completo()
        self.assertEqual([f.tipo for f in self.kardex(tipo='devolucion').filas], ['devolucion', 'devolucion'])
        self.assertEqual(len(self.kardex(tipo='baja').filas), 1)
        self.assertEqual(self.kardex(tipo='compra').filas[0].saldo_unidades, 20)   # el saldo sigue siendo el real

    def test_filtro_por_bodega_con_traslado_entre_bodegas(self):
        principal = bodegas.principal_de(self.matriz, self.dueno)
        sec = bodegas.crear_bodega(self.matriz, self.dueno, 'Bodega Norte')
        self.ajustar('aumento', 4, 'sobrante', bodega=sec)                       # 10 -> 14 (4 en Norte)
        bodegas.trasladar_entre_bodegas(self.matriz, self.dueno, self.producto, sec, principal, 1)
        norte = kardex.construir(self.matriz, self.producto, bodega=sec)
        self.assertEqual([(f.entrada, f.salida, f.saldo_unidades) for f in norte.filas], [(4, 0, 4), (0, 1, 3)])
        self.assertEqual(norte.filas[1].tipo, 'traslado')
        self.assertEqual(norte.cierre_unidades, bodegas.stock_en_bodega(sec, self.producto))
        todas = kardex.construir(self.matriz, self.producto)
        self.assertEqual(todas.cierre_unidades, 14)               # el traslado interno no cambia el total
        self.assertEqual(kardex.conciliacion(self.matriz, self.producto)['bodegas_descuadradas'], [])

    def test_aislamiento_por_empresa_y_traslado_entre_sucursales(self):
        t = self.escenario_completo()
        self.assertEqual(len(kardex.construir(self.sucursal, self.producto).filas), 0)   # aún no lo reciben
        services.confirmar_recepcion(t, self.dueno, self.sucursal)
        suc = kardex.construir(self.sucursal, self.producto)
        self.assertEqual([(f.tipo, f.entrada, f.saldo_unidades) for f in suc.filas], [('traslado', 3, 8)])
        self.assertEqual(suc.apertura_unidades, 5)
        # la sucursal recibe al costo de origen: (5*900 + 3*1500) / 8 = 1125
        self.assertEqual(suc.filas[0].costo_promedio, Decimal('1125.00'))
        self.assertEqual(len(kardex.construir(self.matriz, self.producto).filas), 6)      # no se mezclan
        self.assertEqual(kardex.construir(self.ajena, self.prod_ajeno).filas, [])


class IntegridadKardexTests(BaseKardex):

    def test_no_duplica_movimientos_por_reintentos(self):
        compra = self.comprar(5, 1200)
        venta = self.vender(2)
        url = reverse('sales:sale_void', args=[venta.pk])
        self.client.post(url, {'motivo': 'Anulación de prueba', 'confirmar': 'on'})
        self.client.post(url, {'motivo': 'Anulación de prueba', 'confirmar': 'on'})
        with self.assertRaises(ValueError):
            compras.confirmar_compra(compra, usuario=self.dueno)
        pe = self.pe()
        services.registrar_movimiento_pe(pe, 2, 'venta', clave=f'venta:{venta.pk}-x')
        services.registrar_movimiento_pe(pe, 2, 'venta', clave=f'venta:{venta.pk}-x')       # misma clave: no se repite
        self.assertEqual(M.objects.filter(clave=f'venta:{venta.pk}-x').count(), 1)
        self.assertEqual(sorted(f.tipo for f in self.kardex().filas), ['compra', 'devolucion', 'venta', 'venta'])

    def test_el_historial_sigue_siendo_inmutable(self):
        self.escenario_completo()
        m = M.objects.first()
        with self.assertRaises(RegistroInmutableError):
            m.costo_promedio_posterior = Decimal('1')
            m.save()
        with self.assertRaises(RegistroInmutableError):
            m.delete()
        antes = list(M.objects.order_by('id').values())
        self.kardex(); kardex.conciliacion(self.matriz, self.producto)       # consultar no escribe nada
        self.assertEqual(list(M.objects.order_by('id').values()), antes)

    def test_los_movimientos_nuevos_guardan_el_costo_promedio_posterior(self):
        self.escenario_completo()
        self.assertFalse(M.objects.filter(empresa=self.matriz, costo_promedio_posterior__isnull=True).exists())
        self.assertEqual(M.objects.filter(empresa=self.matriz, origen='compra').get().costo_promedio_posterior, Decimal('1500.00'))


class ConciliacionKardexTests(BaseKardex):

    def test_existencias_previas_sin_historial_se_regularizan_con_saldo_inicial(self):
        self.assertEqual(kardex.conciliacion(self.matriz, self.producto)['estado'], 'sin_historial')
        mov = kardex.conciliar_producto(self.matriz, self.producto, self.dueno)
        self.assertEqual((mov.origen, mov.cantidad, mov.stock_anterior, mov.stock_posterior, mov.costo_unitario),
                         ('saldo_inicial', 10, 0, 10, Decimal('1000.00')))
        self.assertEqual(self.pe().stock, 10)                                   # no toca el stock
        c = kardex.conciliacion(self.matriz, self.producto)
        self.assertEqual((c['estado'], c['cuadrado']), ('ok', True))
        self.assertIsNone(kardex.conciliar_producto(self.matriz, self.producto, self.dueno))   # idempotente
        self.assertEqual(M.objects.filter(origen='saldo_inicial').count(), 1)
        # y el Kardex sigue funcionando con movimientos posteriores
        self.comprar(10, 2000)
        r = self.kardex()
        self.assertEqual((r.cierre_unidades, r.cierre_valor, r.filas[-1].costo_promedio),
                         (20, Decimal('30000.00'), Decimal('1500.00')))

    def test_descuadre_por_flujo_ajeno_no_modifica_lo_anterior_y_se_corrige_con_un_movimiento(self):
        self.ajustar('aumento', 2, 'sobrante')                                  # 12
        ProductoEmpresa.objects.filter(pk=self.pe().pk).update(stock=15)        # cambio sin movimiento
        c = kardex.conciliacion(self.matriz, self.producto)
        self.assertEqual((c['estado'], c['dif_unidades'], c['cuadrado']), ('descuadre', 3, False))
        previos = list(M.objects.order_by('id').values())
        kardex.conciliar_producto(self.matriz, self.producto, self.dueno)
        nuevos = list(M.objects.order_by('id').values())
        self.assertEqual(nuevos[:len(previos)], previos)                        # historia intacta
        self.assertEqual(len(nuevos), len(previos) + 1)
        self.assertTrue(kardex.conciliacion(self.matriz, self.producto)['cuadrado'])
        self.assertEqual(self.kardex().cierre_unidades, 15)

    def test_conciliar_empresa_simula_y_aplica(self):
        sim = kardex.conciliar_empresa(self.matriz, self.dueno, aplicar=False)
        self.assertEqual(len(sim), 1)
        self.assertEqual(M.objects.count(), 0)                                  # simulación: no escribe
        kardex.conciliar_empresa(self.matriz, self.dueno, aplicar=True)
        self.assertEqual(M.objects.filter(origen='saldo_inicial').count(), 1)
        self.assertEqual(kardex.conciliar_empresa(self.matriz, self.dueno, aplicar=True), [])


class VistasKardexTests(BaseKardex):

    def url(self, **q):
        from urllib.parse import urlencode
        return reverse('inventory:kardex') + ('?' + urlencode(q) if q else '')

    def test_pantalla_resumen_y_producto(self):
        self.escenario_completo()
        r = self.client.get(self.url())
        self.assertContains(r, 'Cable HDMI')
        r = self.client.get(self.url(producto=self.producto.pk))
        self.assertContains(r, 'Saldo de apertura')
        self.assertContains(r, 'El Kardex coincide con el inventario')
        for etiqueta in ('Compra', 'Venta', 'Devolución', 'Baja', 'Traslado'):
            self.assertContains(r, etiqueta)

    def test_filtros_invalidos_no_rompen(self):
        r = self.client.get(self.url(producto='abc', desde='no-fecha', hasta='2026-99-99', tipo='x', bodega='zz'))
        self.assertEqual(r.status_code, 200)

    def test_menu_apunta_al_kardex_real(self):
        html = self.client.get(reverse('dashboard:index')).content.decode()
        self.assertIn(reverse('inventory:kardex'), html)
        self.assertNotIn("en-desarrollo/kardex", html)

    def test_sucursal_visible_para_el_dueno_y_no_se_filtra_otra_empresa(self):
        self.escenario_completo()
        r = self.client.get(self.url(sucursal=self.sucursal.pk, producto=self.producto.pk))
        self.assertContains(r, 'Sucursal')
        # una empresa ajena se ignora y se muestra la activa (nunca datos ajenos)
        r = self.client.get(self.url(sucursal=self.ajena.pk))
        self.assertContains(r, 'Cable HDMI')
        self.assertNotContains(r, 'Producto ajeno')
        # el producto ajeno no se puede abrir con el id de otra empresa
        r = self.client.get(self.url(producto=self.prod_ajeno.pk))
        self.assertNotContains(r, 'Saldo de apertura')

    def test_busqueda_de_productos_json(self):
        r = self.client.get(reverse('inventory:kardex_producto_search') + '?q=hdmi')
        self.assertEqual([x['codigo'] for x in r.json()['resultados']], ['P1'])
        self.assertEqual(self.client.get(reverse('inventory:kardex_producto_search') + '?q=ajeno').json()['resultados'], [])

    def test_exportar_excel_y_pdf_de_un_producto(self):
        self.escenario_completo()
        from openpyxl import load_workbook
        r = self.client.get(reverse('inventory:kardex_exportar', args=['xlsx']) + f'?producto={self.producto.pk}')
        self.assertEqual(r.status_code, 200)
        self.assertIn('spreadsheetml', r['Content-Type'])
        hoja = load_workbook(io.BytesIO(r.content)).active
        valores = [[c.value for c in fila] for fila in hoja.iter_rows()]
        enc = next(i for i, f in enumerate(valores) if f[0] == 'Fecha')
        filas = valores[enc + 2: enc + 2 + 6]                                  # tras el saldo de apertura
        self.assertEqual([f[2] for f in filas], ['Compra', 'Venta', 'Devolución', 'Baja', 'Devolución', 'Traslado'])
        self.assertEqual([f[11] for f in filas], [20, 15, 20, 18, 19, 16])
        self.assertEqual(filas[-1][12], 24000.0)
        p = self.client.get(reverse('inventory:kardex_exportar', args=['pdf']) + f'?producto={self.producto.pk}')
        self.assertEqual((p.status_code, p.content[:4]), (200, b'%PDF'))

    def test_exportar_resumen_y_formato_invalido(self):
        for fmt, firma in (('xlsx', b'PK'), ('pdf', b'%PDF')):
            r = self.client.get(reverse('inventory:kardex_exportar', args=[fmt]))
            self.assertEqual((r.status_code, r.content[:len(firma)]), (200, firma))
        self.assertEqual(self.client.get(reverse('inventory:kardex_exportar', args=['doc'])).status_code, 404)

    def test_permisos(self):
        for usuario, esperado in ((self.bodega, 200), (self.gerente, 200), (self.vendedor, 403)):
            self.entrar(usuario)
            self.assertEqual(self.client.get(self.url()).status_code, esperado, usuario.username)
            self.assertEqual(self.client.get(reverse('inventory:kardex_exportar', args=['xlsx'])).status_code, esperado)
        self.entrar(self.gerente)
        r = self.client.post(reverse('inventory:kardex_conciliar'), {'todos': '1'})
        self.assertEqual(r.status_code, 403)                                    # el gerente consulta, no concilia
        self.assertEqual(M.objects.filter(origen='saldo_inicial').count(), 0)

    def test_conciliar_desde_la_pantalla(self):
        self.entrar(self.bodega)
        r = self.client.post(reverse('inventory:kardex_conciliar') + f'?producto={self.producto.pk}')
        self.assertEqual(r.status_code, 302)
        self.assertEqual(M.objects.filter(origen='saldo_inicial', producto=self.producto).count(), 1)
        self.assertTrue(kardex.conciliacion(self.matriz, self.producto)['cuadrado'])
        self.assertEqual(self.client.get(reverse('inventory:kardex_conciliar')).status_code, 405)

    def test_modulo_inventario_desactivado_bloquea(self):
        from platform_admin.models import EmpresaModulo
        EmpresaModulo.objects.filter(empresa=self.matriz, modulo__codigo='inventario').update(activo=False)
        self.assertNotEqual(self.client.get(self.url()).status_code, 200)

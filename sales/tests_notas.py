"""Notas crédito / débito: inventario, caja, tesorería, cartera, duplicados y permisos.

Ejecutar con: python manage.py test sales.tests_notas
"""

from decimal import Decimal

from django.urls import reverse

from cashregister.models import CashMovement, CashSession
from creditos.models import Credito
from inventory import kardex
from inventory.models import MovimientoInventario as M
from inventory.tests_kardex import BaseKardex
from sales import notas
from sales.models import HistorialVenta, NotaVenta, RegistroVentaInmutableError, Sale


class BaseNotas(BaseKardex):

    def setUp(self):
        super().setUp()
        from platform_admin.models import EmpresaModulo, Modulo
        m, _ = Modulo.objects.get_or_create(codigo='creditos', defaults={'nombre': 'Creditos'})
        EmpresaModulo.objects.update_or_create(empresa=self.matriz, modulo=m, defaults={'activo': True})
        self.metodos = {m.codigo: m for m in self.company.metodos_pago.all()}
        self.sesion = CashSession.objects.get(empresa=self.matriz)

    def vender_credito(self, cantidad, abono):
        r = self.client.post(reverse('sales:sale_create'), {
            'origen': 'pos', 'cliente': self.cliente.pk, 'descuento_porcentaje': '0', 'venta_credito': '1',
            'producto_id': [self.producto.pk], 'cantidad': [cantidad], 'precio_unitario': ['2000'], 'descuento_item': ['0'],
            'pago_metodo': [self.metodos['efectivo'].pk] if abono else [], 'pago_valor': [str(abono)] if abono else []})
        self.assertEqual(r.status_code, 302)
        return Sale.objects.order_by('-pk').first()

    def vender_como_dueno(self, cantidad=4):
        return self.vender(cantidad)

    def caja_gerente(self):
        s = self.sesion
        ing = sum(m.valor for m in CashMovement.objects.filter(sesion=s, tipo='ingreso'))
        neg = sum(m.valor for m in CashMovement.objects.filter(sesion=s, tipo='ajuste_negativo'))
        return s.saldo_inicial + ing - neg

    def nc(self, venta, cant, motivo='devolucion', metodo='efectivo', **kw):
        item = venta.items.get()
        return notas.crear_nota_credito(
            venta, self.dueno, {item.pk: cant}, motivo, 'Producto defectuoso devuelto', metodo=self.metodos.get(metodo), **kw)


class NotaCreditoContadoTests(BaseNotas):

    def test_devolucion_parcial_inventario_caja_kardex_e_historial(self):
        venta = self.vender_como_dueno(4)
        stock = self.pe().stock
        caja = self.caja_gerente()
        nota = self.nc(venta, 1)
        self.assertEqual(nota.numero, 'NC-000001')
        self.assertEqual(nota.valor, venta.total / 4)
        self.assertEqual(self.pe().stock, stock + 1)                                  # inventario
        self.assertEqual(self.caja_gerente(), caja - nota.valor)                      # el efectivo sale de la caja de quien emite
        mov = M.objects.get(origen='nota_credito')
        self.assertEqual((mov.cantidad, mov.documento), (1, 'NC-000001'))
        k = kardex.construir(self.matriz, self.producto).filas[-1]
        self.assertEqual((k.tipo, k.entrada, k.documento), ('devolucion', 1, 'NC-000001'))     # Kardex
        h = HistorialVenta.objects.get(accion='nota_credito')
        self.assertEqual((h.referencia, h.usuario, h.nuevo['items'][0]['cantidad']), ('NC-000001', self.dueno, 1))
        venta.refresh_from_db()
        self.assertEqual((venta.estado, venta.total), ('completada', venta.total))     # la factura no cambia

    def test_no_se_puede_devolver_mas_de_lo_vendido_y_la_ultima_cuadra_el_total(self):
        venta = self.vender_como_dueno(3)
        self.nc(venta, 2)
        with self.assertRaises(ValueError):
            self.nc(venta, 2)                                                          # solo queda 1
        ultima = self.nc(venta, 1)
        acreditado = sum(n.valor for n in NotaVenta.objects.filter(venta=venta, tipo='credito'))
        self.assertEqual(acreditado, venta.total)                                      # sin diferencias de redondeo
        self.assertEqual(NotaVenta.objects.count(), 2)
        with self.assertRaises(ValueError):
            self.nc(venta, 1)

    def test_token_evita_notas_duplicadas_por_doble_clic(self):
        venta = self.vender_como_dueno(2)
        stock = self.pe().stock
        a = self.nc(venta, 1, token='abc123')
        b = self.nc(venta, 1, token='abc123')
        self.assertEqual((a.pk, NotaVenta.objects.count(), self.pe().stock, M.objects.filter(origen='nota_credito').count()),
                         (b.pk, 1, stock + 1, 1))

    def test_sin_caja_abierta_para_devolver_efectivo_no_deja_nada_a_medias(self):
        venta = self.vender_como_dueno(2)
        CashSession.objects.filter(usuario=self.dueno).update(estado='cerrada')
        stock = self.pe().stock
        with self.assertRaisesMessage(ValueError, 'abrir tu caja'):
            self.nc(venta, 1)
        self.assertEqual((NotaVenta.objects.count(), self.pe().stock, HistorialVenta.objects.filter(accion='nota_credito').count()), (0, stock, 0))

    def test_reembolso_por_tesoreria_sin_saldo_falla_completo(self):
        venta = self.vender_como_dueno(2)
        stock = self.pe().stock
        with self.assertRaises(ValueError):
            self.nc(venta, 1, metodo='nequi')                                          # Nequi no tiene saldo
        self.assertEqual((NotaVenta.objects.count(), self.pe().stock), (0, stock))

    def test_sin_reingreso_de_stock(self):
        venta = self.vender_como_dueno(2)
        stock = self.pe().stock
        self.nc(venta, 1, reingresa_stock=False)
        self.assertEqual((self.pe().stock, M.objects.filter(origen='nota_credito').count()), (stock, 0))

    def test_anular_una_venta_con_notas_queda_bloqueado(self):
        venta = self.vender_como_dueno(2)
        self.nc(venta, 1)
        r = self.client.post(reverse('sales:sale_void', args=[venta.pk]), {'motivo': 'Error de digitación', 'confirmar': 'on'}, follow=True)
        self.assertContains(r, 'notas crédito/débito emitidas')
        venta.refresh_from_db()
        self.assertEqual(venta.estado, 'completada')

    def test_notas_son_inmutables(self):
        venta = self.vender_como_dueno(2)
        nota = self.nc(venta, 1)
        nota.detalle = 'otro'
        with self.assertRaises(RegistroVentaInmutableError):
            nota.save()
        with self.assertRaises(RegistroVentaInmutableError):
            nota.delete()


class NotaCreditoYDebitoCreditoTests(BaseNotas):

    def credito(self, venta):
        return Credito.objects.get(venta=venta)

    def test_nota_credito_descuenta_la_cartera_y_el_cupo(self):
        venta = self.vender_credito(4, abono=2000)
        c = self.credito(venta)
        saldo, total = c.saldo_pendiente, c.valor_total
        cupo = self.cliente.para_empresa(self.matriz).saldo_utilizado
        nota = self.nc(venta, 1, metodo=None)                                          # cabe en el saldo: sin reembolso
        c.refresh_from_db()
        self.assertEqual((nota.valor_a_cartera, nota.metodo_pago), (nota.valor, None))
        self.assertEqual((c.saldo_pendiente, c.valor_total), (saldo - nota.valor, total - nota.valor))
        self.assertEqual(c.total_abonado, Decimal('2000'))                              # lo ya pagado no cambia
        self.assertEqual(self.cliente.para_empresa(self.matriz).saldo_utilizado, cupo - nota.valor)
        self.assertEqual(c.estado, 'activo')
        self.assertEqual(self.pe().stock, 7)                                            # 10 - 4 + 1

    def test_si_el_cliente_ya_pago_el_excedente_se_reembolsa(self):
        venta = self.vender_credito(2, abono=3000)                                      # total ~4000, pagó 3000, debe ~1000
        c = self.credito(venta)
        item = venta.items.get()
        with self.assertRaisesMessage(ValueError, 'método de pago'):
            notas.crear_nota_credito(venta, self.dueno, {item.pk: 2}, 'devolucion', 'Devuelve todo', metodo=None)
        caja = self.caja_gerente()
        nota = notas.crear_nota_credito(venta, self.dueno, {item.pk: 2}, 'devolucion', 'Devuelve todo', metodo=self.metodos['efectivo'])
        c.refresh_from_db()
        self.assertEqual((c.saldo_pendiente, c.estado, c.valor_total), (Decimal('0'), 'pagado', Decimal('0')))
        self.assertEqual(nota.valor_a_cartera, venta.total - Decimal('3000'))
        self.assertEqual(self.caja_gerente(), caja - Decimal('3000'))                   # reembolsa solo lo ya pagado

    def test_nota_debito_en_credito_suma_al_saldo_y_cupo(self):
        venta = self.vender_credito(2, abono=1000)
        c = self.credito(venta)
        saldo = c.saldo_pendiente
        cupo = self.cliente.para_empresa(self.matriz).saldo_utilizado
        nota = notas.crear_nota_debito(venta, self.dueno, Decimal('500'), 'intereses', 'Intereses de mora')
        c.refresh_from_db()
        self.assertEqual((nota.numero, nota.valor_a_cartera, c.saldo_pendiente), ('ND-000001', Decimal('500'), saldo + 500))
        self.assertEqual(self.cliente.para_empresa(self.matriz).saldo_utilizado, cupo + 500)
        r = self.client.get(reverse('creditos:credito_list'))
        self.assertContains(r, 'Ana')


class NotaDebitoContadoYVistasTests(BaseNotas):

    def test_nota_debito_de_contado_cobra_en_efectivo(self):
        venta = self.vender_como_dueno(2)
        caja = self.caja_gerente()
        nota = notas.crear_nota_debito(venta, self.dueno, Decimal('700'), 'ajuste_precio', 'Diferencia de precio', metodo=self.metodos['efectivo'])
        self.assertEqual(self.caja_gerente(), caja + 700)
        self.assertEqual((nota.numero, HistorialVenta.objects.filter(accion='nota_debito').count()), ('ND-000001', 1))
        with self.assertRaises(ValueError):
            notas.crear_nota_debito(venta, self.dueno, Decimal('0'), 'otro', 'Sin valor', metodo=self.metodos['efectivo'])
        with self.assertRaises(ValueError):
            notas.crear_nota_debito(venta, self.dueno, Decimal('10'), 'otro', 'Sin método')

    def test_pantallas_flujo_completo_y_pdf(self):
        venta = self.vender_como_dueno(3)
        item = venta.items.get()
        url = reverse('sales:nota_credito_nueva', args=[venta.pk])
        self.assertContains(self.client.get(url), 'Nota crédito')
        datos = {f'cant_{item.pk}': '1', 'motivo': 'devolucion', 'detalle': 'Defectuoso', 'metodo': self.metodos['efectivo'].pk,
                 'reingresa': 'on', 'confirmar': 'on', 'token': 'tok1'}
        r = self.client.post(url, datos)
        self.assertEqual(r.status_code, 302)
        self.client.post(url, datos)                                                   # doble envío: misma nota
        self.assertEqual(NotaVenta.objects.count(), 1)
        nota = NotaVenta.objects.get()
        self.assertContains(self.client.get(reverse('sales:nota_detail', args=[venta.pk, nota.pk])), 'NC-000001')
        p = self.client.get(reverse('sales:nota_pdf', args=[venta.pk, nota.pk]))
        self.assertEqual((p.status_code, p.content[:4]), (200, b'%PDF'))
        self.assertContains(self.client.get(reverse('sales:sale_detail', args=[venta.pk])), 'NC-000001')
        # sin confirmar o con datos inválidos no emite nada
        malo = dict(datos, token='tok2', confirmar='')
        malo.pop('confirmar')
        self.assertContains(self.client.post(url, malo), 'Confirma la operación')
        self.assertEqual(NotaVenta.objects.count(), 1)
        nd = self.client.post(reverse('sales:nota_debito_nueva', args=[venta.pk]), {
            'valor': '300', 'motivo': 'otro', 'detalle': 'Cargo adicional', 'metodo': self.metodos['efectivo'].pk, 'confirmar': 'on', 'token': 'tok3'})
        self.assertEqual(nd.status_code, 302)
        self.assertEqual(NotaVenta.objects.filter(tipo='debito').count(), 1)

    def test_permisos_y_aislamiento(self):
        venta = self.vender_como_dueno(2)
        self.entrar(self.vendedor)
        self.assertEqual(self.client.get(reverse('sales:nota_credito_nueva', args=[venta.pk])).status_code, 403)
        self.assertEqual(self.client.get(reverse('sales:nota_debito_nueva', args=[venta.pk])).status_code, 403)
        self.entrar(self.gerente)
        self.assertEqual(self.client.get(reverse('sales:nota_credito_nueva', args=[venta.pk])).status_code, 403)   # por defecto solo cajero/admin
        self.entrar(self.dueno)
        self.assertEqual(self.client.get(reverse('sales:nota_credito_nueva', args=[venta.pk])).status_code, 200)
        self.entrar(self.admin_ajena)
        self.assertEqual(self.client.get(reverse('sales:nota_credito_nueva', args=[venta.pk])).status_code, 404)

    def test_no_aplica_a_ventas_anuladas(self):
        venta = self.vender_como_dueno(2)
        self.client.post(reverse('sales:sale_void', args=[venta.pk]), {'motivo': 'Error de digitación', 'confirmar': 'on'})
        with self.assertRaisesMessage(ValueError, 'completada'):
            self.nc(venta, 1)

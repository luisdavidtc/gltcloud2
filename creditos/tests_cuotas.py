"""Plan de cuotas, mora, pagos de cuota, reportes e integración (Registrar crédito + Cuotas).

Ejecutar con: python manage.py test creditos.tests_cuotas
Reutiliza la base y el flujo real del POS de `creditos.tests`.
"""

import datetime
from decimal import Decimal

from django.urls import reverse
from django.utils import timezone

from cashregister.models import CashMovement
from creditos import services
from creditos.models import AbonoCredito, Credito, CuotaCredito, MovimientoCredito
from creditos.tests import BaseCreditos


def D(x):
    return Decimal(str(x))


class PlanCuotasTests(BaseCreditos):

    def vender_en_cuotas(self, n=4, periodicidad='mensual', interes='0', mora='0', gracia='0', abono=0, primera=''):
        hoy = timezone.localdate()
        datos = {
            'origen': 'pos', 'cliente': self.cliente.pk, 'descuento_porcentaje': '0',
            'producto_id': [self.producto.pk], 'cantidad': [1], 'precio_unitario': ['100000'], 'descuento_item': ['0'],
            'pago_metodo': [self.efectivo.pk] if abono else [], 'pago_valor': [str(abono)] if abono else [],
            'venta_credito': '1', 'numero_cuotas': str(n), 'periodicidad': periodicidad,
            'tasa_interes': interes, 'tasa_mora': mora, 'dias_gracia': gracia,
            'fecha_primera_cuota': primera or (hoy + datetime.timedelta(days=30)).isoformat(),
        }
        return self.client.post(reverse('sales:sale_create'), datos)

    # ---- creación desde el POS ----
    def test_pos_con_cuotas_genera_plan_sin_interes(self):
        r = self.vender_en_cuotas(n=4, abono=20000)
        self.assertEqual(r.status_code, 302)
        c = Credito.objects.get()
        self.assertEqual(c.numero_cuotas, 4)
        self.assertEqual(c.cuotas.count(), 4)
        self.assertEqual(sum(q.capital for q in c.cuotas.all()), D('80000'))
        self.assertEqual(c.saldo_pendiente, D('80000'))
        self.assertEqual(c.monto_financiado, D('80000'))
        self.assertEqual(c.fecha_vencimiento, c.cuotas.first().fecha_vencimiento)
        self.assertTrue(MovimientoCredito.objects.filter(credito=c, tipo='plan').exists())
        self.assertTrue(MovimientoCredito.objects.filter(credito=c, tipo='creacion').exists())

    def test_interes_suma_al_saldo_y_al_cupo_del_cliente(self):
        self.vender_en_cuotas(n=6, interes='2')
        c = Credito.objects.get()
        interes = sum(q.interes for q in c.cuotas.all())
        self.assertGreater(interes, 0)
        self.assertEqual(c.interes_total, interes)
        self.assertEqual(c.saldo_pendiente, D('100000') + interes)
        self.assertEqual(self.saldo_cliente()[0], c.saldo_pendiente)
        self.assertEqual(c.total_abonado, 0)

    def test_sin_cuotas_el_credito_sigue_igual(self):
        self.vender()
        c = Credito.objects.get()
        self.assertEqual(c.numero_cuotas, 0)
        self.assertFalse(c.cuotas.exists())

    def test_datos_invalidos_revierten_toda_la_venta(self):
        r = self.vender_en_cuotas(n=4, periodicidad='diaria')
        self.assertEqual(r.status_code, 200)
        self.assertFalse(Credito.objects.exists())
        self.assertEqual(self.stock(), 10)

    def test_primera_cuota_en_el_pasado_se_rechaza(self):
        ayer = (timezone.localdate() - datetime.timedelta(days=1)).isoformat()
        self.vender_en_cuotas(primera=ayer)
        self.assertFalse(Credito.objects.exists())

    # ---- pagos ----
    def test_pago_de_cuota_completa_y_parcial(self):
        self.vender_en_cuotas(n=4)
        c = Credito.objects.get()
        cuota1 = c.cuotas.get(numero=1)
        r = self.client.post(reverse('creditos:credito_abonar', args=[c.pk]), {
            'valor': str(cuota1.valor_cuota), 'metodo_pago': self.transferencia.pk, 'tipo': 'cuota', 'referencia': 'r1'})
        self.assertEqual(r.status_code, 302)
        cuota1.refresh_from_db()
        self.assertTrue(cuota1.pagada)
        self.assertIsNotNone(cuota1.fecha_pago)
        c.refresh_from_db()
        self.assertEqual(c.saldo_pendiente, D('75000'))
        # abono parcial a la cuota 2
        self.client.post(reverse('creditos:credito_abonar', args=[c.pk]), {
            'valor': '10000', 'metodo_pago': self.transferencia.pk, 'tipo': 'abono', 'referencia': 'r2'})
        cuota2 = c.cuotas.get(numero=2)
        self.assertEqual(cuota2.valor_pagado, D('10000'))
        self.assertEqual(cuota2.saldo, D('15000'))
        self.assertEqual(c.cuotas.get(numero=3).valor_pagado, 0)
        c.refresh_from_db()
        self.assertEqual(c.fecha_vencimiento, cuota2.fecha_vencimiento)
        self.assertEqual(AbonoCredito.objects.filter(tipo='cuota').count(), 1)

    def test_pago_duplicado_con_la_misma_referencia_no_se_repite(self):
        self.vender_en_cuotas(n=2)
        c = Credito.objects.get()
        datos = {'valor': '10000', 'metodo_pago': self.transferencia.pk, 'tipo': 'cuota', 'referencia': 'dup'}
        self.client.post(reverse('creditos:credito_abonar', args=[c.pk]), datos)
        self.client.post(reverse('creditos:credito_abonar', args=[c.pk]), datos)
        self.assertEqual(AbonoCredito.objects.count(), 1)
        c.refresh_from_db()
        self.assertEqual(c.saldo_pendiente, D('90000'))

    def test_pago_en_efectivo_mueve_caja_y_no_puede_exceder_el_saldo(self):
        self.vender_en_cuotas(n=2)
        c = Credito.objects.get()
        self.client.post(reverse('creditos:credito_abonar', args=[c.pk]), {
            'valor': '500000', 'metodo_pago': self.efectivo.pk, 'tipo': 'abono', 'referencia': 'x'})
        self.assertFalse(AbonoCredito.objects.exists())
        self.client.post(reverse('creditos:credito_abonar', args=[c.pk]), {
            'valor': '50000', 'metodo_pago': self.efectivo.pk, 'tipo': 'cuota', 'referencia': 'y'})
        self.assertEqual(CashMovement.objects.filter(tipo='ingreso').count(), 1)

    def test_pagar_todo_cierra_credito_y_todas_las_cuotas(self):
        self.vender_en_cuotas(n=3)
        c = Credito.objects.get()
        self.client.post(reverse('creditos:credito_abonar', args=[c.pk]), {
            'valor': '100000', 'metodo_pago': self.transferencia.pk, 'tipo': 'abono', 'referencia': 'z'})
        c.refresh_from_db()
        self.assertEqual(c.estado, Credito.Estado.PAGADO)
        self.assertTrue(all(q.pagada for q in c.cuotas.all()))
        self.assertEqual(self.saldo_cliente(), (0, 0))

    # ---- mora ----
    def test_mora_se_liquida_al_pagar_una_cuota_vencida(self):
        self.vender_en_cuotas(n=2, mora='3', gracia='0')
        c = Credito.objects.get()
        q1 = c.cuotas.get(numero=1)
        q1.fecha_vencimiento = timezone.localdate() - datetime.timedelta(days=10)
        q1.save()
        c.fecha_vencimiento = q1.fecha_vencimiento
        c.save()
        c.refresh_from_db()
        self.assertEqual(c.estado_deuda, 'vencido')
        esperada = services.mora_causada(CuotaCredito.objects.get(pk=q1.pk), c)
        self.assertEqual(esperada, D('50000') * D('3') / 100 / 30 * 10)
        self.client.post(reverse('creditos:credito_abonar', args=[c.pk]), {
            'valor': '10000', 'metodo_pago': self.transferencia.pk, 'tipo': 'abono', 'referencia': 'm'})
        c.refresh_from_db()
        q1.refresh_from_db()
        self.assertEqual(q1.mora_cobrada, D('500.00'))
        self.assertEqual(c.interes_total, D('500.00'))
        self.assertEqual(c.saldo_pendiente, D('100000') + D('500') - D('10000'))
        self.assertTrue(MovimientoCredito.objects.filter(credito=c, tipo='mora').exists())
        # liquidar de nuevo el mismo día no cobra doble
        self.assertEqual(services.liquidar_mora_empresa(self.empresa)[1], 0)

    def test_dias_de_gracia_evitan_la_mora(self):
        self.vender_en_cuotas(n=2, mora='3', gracia='15')
        c = Credito.objects.get()
        q1 = c.cuotas.get(numero=1)
        q1.fecha_vencimiento = timezone.localdate() - datetime.timedelta(days=10)
        q1.save()
        self.assertEqual(services.mora_causada(q1, c), 0)

    # ---- plan sobre un crédito ya existente (Registrar crédito) ----
    def test_definir_plan_a_un_credito_existente(self):
        self.vender(abonos=[(self.efectivo, 20000)])
        c = Credito.objects.get()
        self.client.post(reverse('creditos:credito_abonar', args=[c.pk]), {
            'valor': '10000', 'metodo_pago': self.transferencia.pk, 'referencia': 'a'})
        r = self.client.get(reverse('creditos:credito_registrar'))
        self.assertContains(r, 'Definir plan')
        url = reverse('creditos:credito_plan', args=[c.pk])
        datos = {'numero_cuotas': '5', 'periodicidad': 'quincenal', 'tasa_interes': '0', 'tasa_mora': '1', 'dias_gracia': '2'}
        sim = self.client.post(url, {**datos, 'accion': 'simular'})
        self.assertEqual(sim.status_code, 200)
        self.assertEqual(len(sim.context['simulacion']['filas']), 5)
        self.assertFalse(CuotaCredito.objects.exists())
        self.client.post(url, {**datos, 'accion': 'guardar'})
        c.refresh_from_db()
        self.assertEqual(c.numero_cuotas, 5)
        self.assertEqual(c.monto_financiado, D('70000'))
        self.assertEqual(c.abonado_previo_plan, D('30000'))
        self.assertEqual(sum(q.valor_cuota for q in c.cuotas.all()), D('70000'))
        # un segundo plan se rechaza
        self.client.post(url, {**datos, 'accion': 'guardar'})
        self.assertEqual(c.cuotas.count(), 5)

    # ---- notas / Ingresos mantienen coherentes las cuotas ----
    def test_sincronizar_es_idempotente(self):
        self.vender_en_cuotas(n=3)
        c = Credito.objects.get()
        services.sincronizar_cuotas(c)
        services.sincronizar_cuotas(c)
        self.assertEqual(sum(q.valor_pagado for q in c.cuotas.all()), 0)

    # ---- anulación ----
    def test_anular_venta_anula_credito_y_cuotas(self):
        self.vender_en_cuotas(n=3, interes='2')
        c = Credito.objects.get()
        services.anular_credito_de_venta(c.venta, self.empresa)
        c.refresh_from_db()
        self.assertEqual(c.estado, 'anulado')
        self.assertTrue(all(q.estado == 'anulada' for q in c.cuotas.all()))
        self.assertEqual(self.saldo_cliente(), (0, 0))
        self.assertTrue(MovimientoCredito.objects.filter(credito=c, tipo='anulacion').exists())


class PantallasYReportesTests(BaseCreditos):

    def setUp(self):
        super().setUp()
        hoy = timezone.localdate()
        self.client.post(reverse('sales:sale_create'), {
            'origen': 'pos', 'cliente': self.cliente.pk, 'descuento_porcentaje': '0', 'producto_id': [self.producto.pk],
            'cantidad': [1], 'precio_unitario': ['100000'], 'descuento_item': ['0'], 'venta_credito': '1',
            'numero_cuotas': '3', 'periodicidad': 'mensual', 'tasa_mora': '2',
            'fecha_primera_cuota': (hoy + datetime.timedelta(days=3)).isoformat()})
        self.credito = Credito.objects.get()

    def test_todas_las_pantallas_responden(self):
        c = self.credito
        urls = [
            reverse('creditos:credito_list'), reverse('creditos:credito_registrar'), reverse('creditos:cuota_list'),
            reverse('creditos:pago_list'), reverse('creditos:mora_list'), reverse('creditos:historial_list'),
            reverse('creditos:cartera'), reverse('creditos:credito_detail', args=[c.pk]),
            reverse('creditos:credito_historial', args=[c.pk]), reverse('creditos:estado_cuenta', args=[c.pk]),
            reverse('creditos:estado_cuenta_cliente', args=[self.cliente.pk]),
            reverse('creditos:pago_list') + '?formato=excel', reverse('creditos:cartera_excel'),
            reverse('creditos:cartera_pdf'), reverse('creditos:estado_cuenta_excel', args=[c.pk]),
            reverse('creditos:estado_cuenta_pdf', args=[c.pk]),
        ]
        for u in urls:
            r = self.client.get(u)
            self.assertEqual(r.status_code, 200, u)

    def test_menu_ya_no_tiene_proximamente_en_creditos_ni_marcas(self):
        html = self.client.get(reverse('creditos:credito_list')).content.decode()
        self.assertIn('Registrar crédito', html)
        self.assertNotIn('creditos-registrar', html)
        self.assertNotIn('inventario-marcas', html)

    def test_cuota_proxima_a_vencer_se_clasifica(self):
        r = self.client.get(reverse('creditos:cuota_list') + '?estado=por_vencer')
        self.assertEqual(len(r.context['cuotas']), 1)

    def test_cartera_agrupa_por_edad(self):
        datos = services.cartera(self.empresa)
        self.assertEqual(datos['total'], D('100000'))
        self.assertEqual(datos['totales']['corriente'], D('100000'))
        q = self.credito.cuotas.get(numero=1)
        q.fecha_vencimiento = timezone.localdate() - datetime.timedelta(days=45)
        q.save()
        datos = services.cartera(self.empresa)
        self.assertEqual(datos['totales']['d31_60'], q.valor_cuota)

    def test_aislamiento_multiempresa(self):
        self.entrar(self.admin2, self.otra)
        c = self.credito
        for nombre in ('credito_detail', 'credito_plan', 'credito_historial', 'estado_cuenta'):
            self.assertEqual(self.client.get(reverse(f'creditos:{nombre}', args=[c.pk])).status_code, 404, nombre)
        self.assertEqual(self.client.get(reverse('creditos:estado_cuenta_cliente', args=[self.cliente.pk])).status_code, 404)
        self.assertEqual(self.client.get(reverse('creditos:cartera')).context['datos']['total'], 0)
        self.assertEqual(len(self.client.get(reverse('creditos:cuota_list')).context['cuotas']), 0)
        r = self.client.post(reverse('creditos:credito_abonar', args=[c.pk]), {
            'valor': '1000', 'metodo_pago': self.transferencia.pk})
        self.assertEqual(r.status_code, 404)

    def test_historial_incluye_creacion_plan_y_pagos(self):
        self.client.post(reverse('creditos:credito_abonar', args=[self.credito.pk]), {
            'valor': '5000', 'metodo_pago': self.transferencia.pk, 'referencia': 'h'})
        tipos = [e['tipo'] for e in services.historial_credito(self.credito)]
        for t in ('creacion', 'plan', 'pago'):
            self.assertIn(t, tipos)

"""Garantías de venta: alta, consulta, reclamos, devoluciones y WhatsApp.

Ejecutar con: python manage.py test sales.tests_garantias
"""

from datetime import date, timedelta
from urllib.parse import parse_qs, urlparse

from django.urls import reverse
from django.utils import timezone

from inventory.tests_kardex import BaseKardex
from sales import garantias, notas
from sales.models import EnvioVenta, GarantiaVenta, HistorialVenta, Sale


class GarantiasTests(BaseKardex):

    def setUp(self):
        super().setUp()
        self.metodos = {m.codigo: m for m in self.company.metodos_pago.all()}
        self.venta = self.vender(2)
        self.item = self.venta.items.get()

    def crear(self, meses=6):
        return garantias.crear_garantias(self.venta, self.dueno, {self.item.pk: meses}, 'Cubre defectos de fábrica', 'Caja original')[0]

    def test_alta_con_fechas_condiciones_y_historial(self):
        g = self.crear(6)
        inicio = timezone.localtime(self.venta.fecha).date()
        self.assertEqual((g.fecha_inicio, g.producto, g.cliente, g.estado, g.condiciones), (inicio, self.producto, self.cliente, 'activa', 'Cubre defectos de fábrica'))
        self.assertEqual(g.fecha_vencimiento, garantias.sumar_meses(inicio, 6))
        self.assertEqual(HistorialVenta.objects.filter(accion='garantia').count(), 1)

    def test_no_duplica_ni_acepta_datos_invalidos(self):
        self.crear(6)
        with self.assertRaisesMessage(ValueError, 'ya tiene garantía'):
            self.crear(12)
        self.assertEqual(GarantiaVenta.objects.count(), 1)
        v2 = self.vender(1)
        for espec, texto in (({v2.items.get().pk: 5}, 'inválida'), ({v2.items.get().pk: 0}, 'al menos un producto')):
            with self.assertRaisesMessage(ValueError, texto):
                garantias.crear_garantias(v2, self.dueno, espec)

    def test_sumar_meses_ajusta_fin_de_mes(self):
        self.assertEqual(garantias.sumar_meses(date(2026, 1, 31), 1), date(2026, 2, 28))
        self.assertEqual(garantias.sumar_meses(date(2026, 11, 7), 12), date(2027, 11, 7))

    def test_estados_efectivos_y_filtros(self):
        g = self.crear(1)
        self.assertIn(g.estado_efectivo, ('por_vencer', 'vigente'))
        GarantiaVenta.objects.filter(pk=g.pk).update(fecha_vencimiento=timezone.localdate() - timedelta(days=1))
        g.refresh_from_db()
        self.assertEqual(g.estado_efectivo, 'vencida')
        url = reverse('sales:garantia_list')
        self.assertContains(self.client.get(url + '?estado=vencida'), self.producto.nombre)
        self.assertNotContains(self.client.get(url + '?estado=vigente'), self.producto.nombre)
        self.assertContains(self.client.get(url + '?q=Ana'), self.producto.nombre)
        self.assertNotContains(self.client.get(url + '?q=zzz'), self.producto.nombre)
        with self.assertRaisesMessage(ValueError, 'vencida'):
            garantias.registrar_reclamo(g, self.dueno, 'No enciende el equipo')

    def test_reclamo(self):
        g = self.crear(12)
        r = self.client.post(reverse('sales:garantia_reclamo', args=[g.pk]), {'observacion': 'No enciende'})
        self.assertEqual(r.status_code, 302)
        g.refresh_from_db()
        self.assertEqual(g.estado, 'reclamada')
        self.assertIn('No enciende', g.observaciones)
        self.assertIn('Caja original', g.observaciones)                               # lo anterior se conserva
        with self.assertRaisesMessage(ValueError, 'ya no está activa'):
            garantias.registrar_reclamo(g, self.dueno, 'Otro reclamo distinto')

    def test_devolucion_total_anula_la_garantia_y_parcial_no(self):
        g = self.crear(12)
        notas.crear_nota_credito(self.venta, self.dueno, {self.item.pk: 1}, 'devolucion', 'Devuelve una', metodo=self.metodos['efectivo'])
        g.refresh_from_db()
        self.assertEqual(g.estado, 'activa')
        notas.crear_nota_credito(self.venta, self.dueno, {self.item.pk: 1}, 'devolucion', 'Devuelve la otra', metodo=self.metodos['efectivo'])
        g.refresh_from_db()
        self.assertEqual(g.estado, 'anulada')

    def test_anular_la_venta_anula_sus_garantias(self):
        g = self.crear(12)
        self.client.post(reverse('sales:sale_void', args=[self.venta.pk]), {'motivo': 'Error de digitación', 'confirmar': 'on'})
        g.refresh_from_db()
        self.assertEqual(g.estado, 'anulada')
        with self.assertRaisesMessage(ValueError, 'completadas'):
            garantias.crear_garantias(self.venta, self.dueno, {self.item.pk: 6})

    def test_pantallas_y_whatsapp(self):
        url = reverse('sales:garantia_nueva', args=[self.venta.pk])
        self.assertContains(self.client.get(url), self.producto.nombre)
        r = self.client.post(url, {f'meses_{self.item.pk}': '12', 'condiciones': 'Solo defectos de fábrica'})
        self.assertRedirects(r, reverse('sales:garantia_list'))
        g = GarantiaVenta.objects.get()
        self.assertContains(self.client.get(reverse('sales:garantia_detail', args=[g.pk])), 'Solo defectos de fábrica')
        self.cliente.celular = '3001234567'
        self.cliente.save()
        w = self.client.post(reverse('sales:garantia_whatsapp', args=[g.pk]))
        u = urlparse(w['Location'])
        texto = parse_qs(u.query)['text'][0]
        self.assertEqual(u.path, '/573001234567')
        self.assertIn(self.producto.nombre, texto)
        self.assertIn(g.fecha_vencimiento.strftime('%d/%m/%Y'), texto)
        e = EnvioVenta.objects.get()
        self.assertEqual((e.contenido, e.estado), ('garantia', 'compartido'))
        self.assertContains(self.client.get(reverse('sales:sale_detail', args=[self.venta.pk])), 'Garantía')

    def test_permisos_y_aislamiento(self):
        g = self.crear(6)
        self.entrar(self.gerente)
        self.assertEqual(self.client.get(reverse('sales:garantia_list')).status_code, 403)
        self.entrar(self.admin_ajena)
        self.assertEqual(self.client.get(reverse('sales:garantia_detail', args=[g.pk])).status_code, 404)
        self.assertEqual(self.client.get(reverse('sales:garantia_nueva', args=[self.venta.pk])).status_code, 404)
        self.assertNotContains(self.client.get(reverse('sales:garantia_list')), self.producto.nombre)

"""Anulación con motivo obligatorio e historial auditable de la venta.

Ejecutar con: python manage.py test sales.tests_trazabilidad
"""

from django.urls import reverse

from inventory.models import MovimientoInventario as M
from inventory.tests_kardex import BaseKardex
from sales.models import HistorialVenta, RegistroVentaInmutableError, Sale


class AnulacionTrazableTests(BaseKardex):

    def setUp(self):
        super().setUp()
        self.venta = self.vender(2)
        self.url = reverse('sales:sale_void', args=[self.venta.pk])

    def test_sin_motivo_o_sin_confirmar_no_anula(self):
        for datos in ({}, {'motivo': 'abc', 'confirmar': 'on'}, {'motivo': 'Error de digitación'}):
            r = self.client.post(self.url, datos)
            self.assertEqual(r.status_code, 200)
            self.assertContains(r, 'indica el motivo')
        self.venta.refresh_from_db()
        self.assertEqual((self.venta.estado, HistorialVenta.objects.count(), M.objects.filter(origen='anulacion_venta').count()),
                         ('completada', 0, 0))

    def test_anulacion_registra_historial_completo_y_stock_una_sola_vez(self):
        antes = self.pe().stock
        datos = {'motivo': 'Cliente desistió de la compra', 'confirmar': 'on'}
        self.assertEqual(self.client.post(self.url, datos).status_code, 302)
        self.assertEqual(self.client.post(self.url, datos).status_code, 302)     # doble clic: no repite nada
        self.venta.refresh_from_db()
        self.assertEqual((self.venta.estado, self.venta.motivo_anulacion, self.venta.anulada_por),
                         ('anulada', 'Cliente desistió de la compra', self.dueno))
        self.assertIsNotNone(self.venta.fecha_anulacion)
        self.assertEqual(self.pe().stock, antes + 2)
        h = HistorialVenta.objects.get()
        self.assertEqual((h.accion, h.usuario, h.motivo, h.referencia), ('anulacion', self.dueno, 'Cliente desistió de la compra', self.venta.numero))
        self.assertEqual((h.anterior['estado'], h.nuevo['estado']), ('completada', 'anulada'))
        self.assertEqual(h.anterior['pagos'][0]['metodo'], 'Efectivo')
        self.assertEqual(M.objects.filter(origen='anulacion_venta').count(), 1)

    def test_historial_es_inmutable(self):
        self.client.post(self.url, {'motivo': 'Error de digitación', 'confirmar': 'on'})
        h = HistorialVenta.objects.get()
        h.motivo = 'otro'
        with self.assertRaises(RegistroVentaInmutableError):
            h.save()
        with self.assertRaises(RegistroVentaInmutableError):
            h.delete()

    def test_pantalla_ver_cambios(self):
        self.assertContains(self.client.get(reverse('sales:sale_historial', args=[self.venta.pk])), 'no tiene modificaciones')
        self.client.post(self.url, {'motivo': 'Error de digitación', 'confirmar': 'on'})
        r = self.client.get(reverse('sales:sale_historial', args=[self.venta.pk]))
        self.assertContains(r, 'Error de digitación')
        self.assertContains(r, 'Anulación')
        self.assertContains(self.client.get(reverse('sales:sale_detail', args=[self.venta.pk])), 'Ver cambios')
        self.entrar(self.admin_ajena)
        self.assertEqual(self.client.get(reverse('sales:sale_historial', args=[self.venta.pk])).status_code, 404)

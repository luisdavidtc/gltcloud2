"""Cambio de forma de pago con reversión auditable en caja.

Ejecutar con: python manage.py test sales.tests_cambio_pago
"""

from decimal import Decimal

from django.urls import reverse

from cashregister.models import CashMovement, CashSession
from inventory.tests_kardex import BaseKardex
from sales.models import HistorialVenta, Sale


class CambioFormaPagoTests(BaseKardex):

    def setUp(self):
        super().setUp()
        self.metodos = {m.codigo: m for m in self.company.metodos_pago.all()}
        self.venta = self.vender(2)                       # contado en efectivo, total 4000*? (ver total)
        self.sesion = CashSession.objects.get(empresa=self.matriz)
        self.url = reverse('sales:sale_cambiar_pago', args=[self.venta.pk])

    def cambiar(self, lineas, motivo='El cliente pagó por transferencia', confirmar=True):
        datos = {'pago_metodo': [self.metodos[c].pk for c, _ in lineas], 'pago_valor': [str(v) for _, v in lineas],
                 'motivo': motivo}
        if confirmar:
            datos['confirmar'] = 'on'
        return self.client.post(self.url, datos)

    def efectivo_en_caja(self):
        ing = sum(m.valor for m in CashMovement.objects.filter(sesion=self.sesion, tipo='ingreso'))
        neg = sum(m.valor for m in CashMovement.objects.filter(sesion=self.sesion, tipo='ajuste_negativo'))
        return ing - neg

    def test_efectivo_a_transferencia_ajusta_caja_y_deja_historial(self):
        total = self.venta.total
        self.assertEqual(self.efectivo_en_caja(), total)
        r = self.cambiar([('nequi', total)])
        self.assertEqual(r.status_code, 302)
        self.venta.refresh_from_db()
        self.assertEqual(self.venta.metodo_pago, 'nequi')
        self.assertEqual([(p.metodo_pago.codigo, p.valor) for p in self.venta.pagos.all()], [('nequi', total)])
        self.assertEqual(self.efectivo_en_caja(), 0)                        # el efectivo salió de la caja…
        self.assertEqual(CashMovement.objects.filter(venta_relacionada=self.venta).count(), 2)   # …sin tocar el ingreso original
        h = HistorialVenta.objects.get(accion='cambio_pago')
        self.assertEqual((h.usuario, h.motivo, h.referencia), (self.dueno, 'El cliente pagó por transferencia', self.venta.numero))
        self.assertEqual([p['metodo'] for p in h.anterior['pagos']], ['Efectivo'])
        self.assertEqual([p['metodo'] for p in h.nuevo['pagos']], ['Nequi'])
        self.assertEqual((h.anterior['efectivo_en_caja'], h.nuevo['efectivo_en_caja']), (str(total), '0'))

    def test_a_pago_mixto_y_de_vuelta_a_efectivo(self):
        total = self.venta.total
        mitad = total / 2
        self.cambiar([('efectivo', mitad), ('nequi', total - mitad)], motivo='Pagó mitad y mitad')
        self.venta.refresh_from_db()
        self.assertEqual(self.venta.metodo_pago, Sale.MetodoPago.MIXTO)
        self.assertEqual(self.efectivo_en_caja(), mitad)
        self.cambiar([('efectivo', total)], motivo='Vuelve a efectivo')
        self.assertEqual(self.efectivo_en_caja(), total)
        self.assertEqual(HistorialVenta.objects.filter(accion='cambio_pago').count(), 2)

    def test_anular_despues_de_cambiar_reversa_solo_el_neto(self):
        total = self.venta.total
        self.cambiar([('efectivo', total / 2), ('nequi', total / 2)])
        self.client.post(reverse('sales:sale_void', args=[self.venta.pk]), {'motivo': 'Devolución total', 'confirmar': 'on'})
        self.assertEqual(self.efectivo_en_caja(), 0)                        # ni de más ni de menos
        self.client.post(reverse('sales:sale_void', args=[self.venta.pk]), {'motivo': 'Devolución total', 'confirmar': 'on'})
        self.assertEqual(self.efectivo_en_caja(), 0)

    def test_anular_venta_que_paso_de_efectivo_a_transferencia_no_descuenta_dos_veces(self):
        self.cambiar([('nequi', self.venta.total)])
        self.client.post(reverse('sales:sale_void', args=[self.venta.pk]), {'motivo': 'Error de digitación', 'confirmar': 'on'})
        self.assertEqual(self.efectivo_en_caja(), 0)

    def test_validaciones(self):
        total = self.venta.total
        for lineas, texto in (
            ([('nequi', total - 1)], 'deben sumar exactamente'),
            ([('efectivo', total + 1)], 'deben sumar exactamente'),
            ([('credito', total)], 'Método de pago inválido'),                    # Crédito no se ofrece aquí
        ):
            r = self.cambiar(lineas)
            self.assertEqual(r.status_code, 200)
            self.assertContains(r, texto)
        # sin motivo / sin confirmar
        self.assertEqual(self.cambiar([('nequi', total)], motivo='ab').status_code, 200)
        self.assertEqual(self.cambiar([('nequi', total)], confirmar=False).status_code, 200)
        self.venta.refresh_from_db()
        self.assertEqual(self.venta.metodo_pago, 'efectivo')
        self.assertEqual(HistorialVenta.objects.count(), 0)
        self.assertEqual(self.efectivo_en_caja(), total)

    def test_no_se_puede_con_la_caja_cerrada(self):
        self.sesion.estado = 'cerrada'
        self.sesion.save()
        r = self.cambiar([('nequi', self.venta.total)])
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'caja de la venta siga abierta')
        self.assertEqual(HistorialVenta.objects.count(), 0)

    def test_no_aplica_a_ventas_anuladas_ni_a_credito(self):
        self.client.post(reverse('sales:sale_void', args=[self.venta.pk]), {'motivo': 'Error de digitación', 'confirmar': 'on'})
        self.assertContains(self.cambiar([('nequi', self.venta.total)]), 'completada')

    def test_permisos(self):
        self.entrar(self.vendedor)
        self.assertEqual(self.client.get(self.url).status_code, 403)      # por defecto solo gerente/admin
        self.entrar(self.gerente)
        self.assertEqual(self.client.get(self.url).status_code, 200)
        self.entrar(self.admin_ajena)
        self.assertEqual(self.client.get(self.url).status_code, 404)

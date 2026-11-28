from dataclasses import replace
from datetime import timedelta
from decimal import Decimal

from django.test import TestCase
from django.utils import timezone

from clients.models import Client
from sales.models import Sale
from tenants.models import Empresa

from .adaptadores import CodigoQR, Confirmacion
from .models import Cobro, ConfiguracionRecaudo
from .services import ErrorRecaudo, generar_qr, preparar_cobro, recibir_confirmacion


class Simulador:
    codigo = 'simulador'
    entorno = 'sandbox'

    def crear_qr(self, *, comercio, referencia, monto, moneda, vence_en):
        return CodigoQR('referencia-simulada', f'SIMULACION:{referencia}:{monto}:{moneda}', vence_en)

    def verificar_confirmacion(self, *, comercio, cuerpo, cabeceras):
        if cuerpo != b'evento de prueba':
            raise ErrorRecaudo('Evento inválido.')
        return self.evento


class RecaudoTests(TestCase):
    def setUp(self):
        self.empresa = Empresa.objects.create(nombre_comercial='Prueba GLT', nit='900123456', estado='activa')
        cliente = Client.objects.create(empresa=self.empresa, nombre='Cliente', documento='123')
        self.venta = Sale.objects.create(empresa=self.empresa, cliente=cliente, estado=Sale.Estado.PENDIENTE,
                                        total=Decimal('20000.35'))
        ConfiguracionRecaudo.objects.create(empresa=self.empresa, proveedor='simulador',
                                            comercio='comercio-1', habilitado_sandbox=True)
        self.vence = timezone.now() + timedelta(minutes=5)
        self.cobro = preparar_cobro(empresa=self.empresa, venta_id=self.venta.pk, vence_en=self.vence)
        self.adaptador = Simulador()
        generar_qr(empresa=self.empresa, referencia=self.cobro.referencia, adaptador=self.adaptador)
        self.adaptador.evento = Confirmacion('evento-1', 'pago-1', self.cobro.referencia,
                                             'referencia-simulada', 'comercio-1', self.venta.total, 'COP')

    def confirmar(self, cuerpo=b'evento de prueba'):
        return recibir_confirmacion(empresa=self.empresa, adaptador=self.adaptador, cuerpo=cuerpo, cabeceras={})

    def test_confirma_monto_exacto_y_no_duplica(self):
        self.assertIn('20000.35', Cobro.objects.get(pk=self.cobro.pk).contenido_qr)
        self.assertEqual(preparar_cobro(empresa=self.empresa, venta_id=self.venta.pk, vence_en=self.vence), self.cobro)
        evento = self.confirmar()
        self.assertEqual(evento.resultado, 'recaudado')
        self.assertEqual(self.confirmar().pk, evento.pk)
        self.assertEqual(self.cobro.eventos.count(), 1)
        self.venta.refresh_from_db()
        self.assertEqual(self.venta.estado, Sale.Estado.PENDIENTE)

    def test_rechazo_y_revision(self):
        with self.assertRaises(ErrorRecaudo):
            self.confirmar(b'evento sin autenticar')
        self.adaptador.evento = replace(self.adaptador.evento, monto=Decimal('20000.34'))
        self.assertEqual(self.confirmar().resultado, 'revision')
        self.cobro.refresh_from_db()
        self.assertEqual(self.cobro.estado, Cobro.Estado.REVISION)

    def test_confirmacion_tardia_no_interfiere_con_nuevo_cobro(self):
        Cobro.objects.filter(pk=self.cobro.pk).update(estado=Cobro.Estado.VENCIDO)
        nuevo = preparar_cobro(empresa=self.empresa, venta_id=self.venta.pk, vence_en=self.vence)
        self.assertNotEqual(nuevo.pk, self.cobro.pk)
        self.assertEqual(self.confirmar().resultado, 'revision')
        nuevo.refresh_from_db()
        self.assertEqual(nuevo.estado, Cobro.Estado.NUEVO)

from datetime import datetime, time, timezone
from unittest.mock import patch

from django.db import IntegrityError, transaction
from django.template.loader import get_template
from django.test import RequestFactory, TestCase
from django.urls import reverse

from accounts.models import CustomUser
from clients.models import Client
from company.models import Company, PaymentMethod
from platform_admin.models import EmpresaModulo, Modulo
from sales.models import Sale, SalePayment
from tenants.models import Empresa

from .arqueos import ConfiguracionCajaForm, cajas_disponibles, parcial
from .daily import expirar_sesiones
from .denominations import DENOMINACIONES
from .models import CajaConfigurada, CashMovement, CashSession
from .services import cerrar_caja


class CajasConfiguradasTests(TestCase):
    def setUp(self):
        reloj = patch('django.utils.timezone.now', return_value=datetime(2026, 11, 26, 15, tzinfo=timezone.utc))
        self.ahora = reloj.start()
        self.addCleanup(reloj.stop)
        self.empresa = Empresa.objects.create(nombre_comercial='Sucursal de prueba', nit='8001', estado='activa')
        modulo, _ = Modulo.objects.get_or_create(codigo='caja', defaults={'nombre': 'Caja'})
        EmpresaModulo.objects.create(empresa=self.empresa, modulo=modulo, activo=True)
        self.operador = self.usuario('operador')
        self.otro = self.usuario('otro')
        self.caja = CajaConfigurada.objects.create(empresa=self.empresa, nombre='Caja', responsable=self.operador,
                                                   efectivo_inicial=1000, limite_efectivo=2000, exigir_base=True)
        self.cantidades = {str(d): int(d == 1000) for d in DENOMINACIONES}

    def usuario(self, nombre):
        return CustomUser.objects.create_user(username=nombre, empresa=self.empresa, role='cajero')

    def abrir(self, usuario):
        return CashSession.objects.create(empresa=self.empresa, caja=self.caja, usuario=usuario,
                                          apertura_denominaciones=self.cantidades, saldo_inicial=0)

    def test_apertura_con_control_de_operador_y_exclusividad(self):
        with self.assertRaisesMessage(ValueError, 'no está habilitada'):
            self.abrir(self.otro)
        sesion = self.abrir(self.operador)
        self.assertEqual(sesion.saldo_inicial, 1000)
        self.caja.operadores.add(self.otro)
        self.assertFalse(cajas_disponibles(self.empresa, self.otro).exists())
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.abrir(self.otro)

    def test_arqueo_parcial_y_cierre_definitivo(self):
        sesion = self.abrir(self.operador)
        CashMovement.objects.create(sesion=sesion, usuario=self.operador, tipo='ingreso', concepto='Entrada', valor=500)
        with self.assertRaisesMessage(ValueError, 'fuera de los límites'):
            CashMovement.objects.create(sesion=sesion, usuario=self.operador, tipo='ingreso', concepto='Entrada', valor=600)
        request = RequestFactory().post('/', {f'cantidad_{d}': n for d, n in self.cantidades.items()})
        request.empresa, request.user = self.empresa, self.operador
        request.rol_en_empresa = 'cajero'
        with patch('cashregister.arqueos.messages.success'):
            self.assertEqual(parcial(request, sesion.pk).status_code, 302)
        conteo = sesion.arqueos_parciales.get()
        self.assertEqual(conteo.diferencia, -500)
        self.assertIn(
            'Arqueo parcial',
            get_template('cashregister/parcial_ticket.html').render({'sesion': sesion, 'arqueo': conteo}),
        )
        self.assertEqual(reverse('cashregister:parcial_ticket', args=[sesion.pk, conteo.pk]),
                         f'/caja/{sesion.pk}/arqueos/{conteo.pk}/ticket/')
        with self.assertRaisesMessage(ValueError, 'por denominación'):
            cerrar_caja(sesion, None, usuario=self.operador, total_directo=1000)
        cerrar_caja(sesion, self.cantidades, usuario=self.operador)
        self.assertEqual(sesion.diferencia, -500)
        with self.assertRaises(ValueError):
            cerrar_caja(sesion, self.cantidades, usuario=self.operador)

    def test_completar_conteo_tras_cierre_automatico(self):
        sesion = self.abrir(self.operador)
        self.ahora.return_value = datetime(2026, 11, 27, 15, tzinfo=timezone.utc)
        expirar_sesiones(self.empresa)
        sesion.refresh_from_db()
        self.assertTrue(sesion.arqueo_pendiente)
        hora_de_cierre = sesion.fecha_cierre
        cerrar_caja(sesion, self.cantidades, usuario=self.operador)
        sesion.refresh_from_db()
        self.assertEqual(sesion.fecha_cierre, hora_de_cierre)
        self.assertEqual(sesion.efectivo_contado, 1000)
        with self.assertRaises(ValueError):
            cerrar_caja(sesion, self.cantidades, usuario=self.operador)

    def test_corte_configurado_cierra_antes_del_horario_general(self):
        self.caja.cierre_a_las = time(11)
        self.caja.save()
        sesion = self.abrir(self.operador)
        self.ahora.return_value = datetime(2026, 11, 26, 16, tzinfo=timezone.utc)
        expirar_sesiones(self.empresa)
        sesion.refresh_from_db()
        self.assertTrue(sesion.arqueo_pendiente)
        self.assertEqual(sesion.fecha_cierre, self.ahora.return_value)
        with self.assertRaisesMessage(ValueError, 'horario de cierre'):
            self.abrir(self.operador)

    def test_restriccion_de_metodos(self):
        sesion = self.abrir(self.operador)
        empresa = Company.para_empresa(self.empresa)
        metodo, _ = PaymentMethod.objects.get_or_create(company=empresa, codigo='efectivo', defaults={'nombre': 'Efectivo'})
        cliente = Client.objects.create(empresa=self.empresa, nombre='Cliente', documento='123')
        venta = Sale.objects.create(empresa=self.empresa, cliente=cliente, vendedor=self.operador,
                                    sesion_caja=sesion, total=1000)
        with self.assertRaisesMessage(ValueError, 'no está habilitado'):
            SalePayment.objects.create(venta=venta, metodo_pago=metodo, valor=1000)
        self.caja.metodos.add(metodo)
        pago = SalePayment.objects.create(venta=venta, metodo_pago=metodo, valor=1000)
        self.assertEqual(pago.venta.sesion_caja_id, sesion.pk)

    def test_configuracion_guarda_permisos_y_auditoria(self):
        empresa = Company.para_empresa(self.empresa)
        metodo, _ = PaymentMethod.objects.get_or_create(company=empresa, codigo='efectivo', defaults={'nombre': 'Efectivo'})
        form = ConfiguracionCajaForm({
            'nombre': 'Otra caja', 'responsable': self.operador.pk, 'operadores': [self.otro.pk],
            'metodos': [metodo.pk], 'efectivo_inicial': '1000', 'limite_efectivo': '2000', 'activa': 'on',
        }, empresa=self.empresa)
        self.assertTrue(form.is_valid(), form.errors)
        caja = form.save()
        self.assertTrue(caja.permite(self.otro))
        self.assertTrue(caja.historial.first().metodos.filter(paymentmethod=metodo).exists())

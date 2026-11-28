"""Regresión diaria: ejecutar con manage.py test cashregister.test_daily_cash."""
from datetime import datetime, timezone as dt_timezone
from decimal import Decimal
from unittest.mock import patch

from django.db import transaction
from django.test import TestCase, override_settings, RequestFactory
from django.utils import timezone

from accounts.models import CustomUser
from tenants.models import Empresa
from platform_admin.models import Modulo, EmpresaModulo
from clients.models import Client
from sales.models import Sale
from .models import CashSession, CashMovement
from .forms import CashSessionOpenForm, CashSessionCloseForm
from .denominations import DENOMINACIONES, calcular_arqueo
from .daily import expirar_sesiones, validar_sesion_actual, fecha_operacion
from .services import caja_abierta_de, cerrar_caja
from .middleware import DailyCashMiddleware
from .views import cash_open, movement_create, session_detail

DAY1 = datetime(2026, 10, 2, 15, tzinfo=dt_timezone.utc)
DAY2 = datetime(2026, 10, 3, 15, tzinfo=dt_timezone.utc)


def arqueo(**valores):
    return {str(d): valores.get(str(d), 0) for d in DENOMINACIONES}


@override_settings(TIME_ZONE='America/Bogota', USE_TZ=True)
class DailyCashTests(TestCase):
    def setUp(self):
        self.clock = patch('django.utils.timezone.now', return_value=DAY1)
        self.now = self.clock.start()
        self.addCleanup(self.clock.stop)
        self.empresa = Empresa.objects.create(nombre_comercial='Caja A', nit='100', estado='activa')
        self.otra = Empresa.objects.create(nombre_comercial='Caja B', nit='200', estado='activa')
        self.usuario = CustomUser.objects.create_user(username='cajero', password='clave', empresa=self.empresa, role='cajero')
        self.otro_usuario = CustomUser.objects.create_user(username='otro', password='clave', empresa=self.otra, role='cajero')
        self.modulo, _ = Modulo.objects.get_or_create(codigo='caja', defaults={'nombre': 'Caja'})
        EmpresaModulo.objects.update_or_create(empresa=self.empresa, modulo=self.modulo, defaults={'activo': True})
        EmpresaModulo.objects.update_or_create(empresa=self.otra, modulo=self.modulo, defaults={'activo': True})
        self.cliente = Client.objects.create(empresa=self.empresa, nombre='Cliente', documento='123')
        self.sesion = self.abrir()

    def abrir(self):
        return CashSession.objects.create(
            empresa=self.empresa, usuario=self.usuario, saldo_inicial=999,
            apertura_denominaciones=arqueo(**{'100000': 2, '50000': 1}),
        )

    def venta(self, sesion=None):
        return Sale.objects.create(
            empresa=self.empresa, cliente=self.cliente, vendedor=self.usuario,
            sesion_caja=sesion or self.sesion, total=1000,
        )

    def test_a_apertura_y_total_del_backend(self):
        self.assertEqual(self.sesion.business_date.isoformat(), '2026-10-02')
        self.assertEqual(self.sesion.saldo_inicial, Decimal('250000'))
        self.assertEqual(caja_abierta_de(self.usuario, self.empresa).pk, self.sesion.pk)

    def test_b_venta_dia_actual(self):
        self.assertEqual(self.venta().sesion_caja_id, self.sesion.pk)

    def test_c_sesion_anterior_no_operable(self):
        self.now.return_value = DAY2
        with transaction.atomic(), self.assertRaises(ValueError):
            validar_sesion_actual(self.sesion, self.usuario, self.empresa)

    def test_d_requiere_nueva_apertura(self):
        self.now.return_value = DAY2
        self.assertIsNone(caja_abierta_de(self.usuario, self.empresa))
        self.sesion.refresh_from_db()
        self.assertEqual(self.sesion.estado, 'cerrada')
        self.assertEqual(self.sesion.motivo_cierre, 'Cierre automático diario 23:59')

    def test_e_apertura_dia_siguiente(self):
        self.now.return_value = DAY2
        expirar_sesiones(self.empresa)
        nueva = self.abrir()
        self.assertNotEqual(nueva.pk, self.sesion.pk)
        self.assertEqual(nueva.business_date.isoformat(), '2026-10-03')
        self.assertEqual(self.venta(nueva).sesion_caja_id, nueva.pk)

    def test_f_venta_sin_caja(self):
        with self.assertRaisesMessage(ValueError, 'CAJA CERRADA'):
            Sale.objects.create(empresa=self.empresa, cliente=self.cliente, vendedor=self.usuario, total=1)

    def test_g_cierre_esperado_contado_diferencia_auditoria(self):
        CashMovement.objects.create(sesion=self.sesion, usuario=self.usuario, tipo='ingreso', concepto='Ingreso', valor=1000)
        cerrar_caja(self.sesion, arqueo(**{'100000': 2, '50000': 1}), usuario=self.usuario)
        self.sesion.refresh_from_db()
        self.assertEqual(self.sesion.efectivo_esperado, Decimal('251000'))
        self.assertEqual(self.sesion.efectivo_contado, Decimal('250000'))
        self.assertEqual(self.sesion.diferencia, Decimal('-1000'))
        self.assertEqual(self.sesion.historial.first().diferencia, Decimal('-1000'))
        self.assertEqual(self.sesion.historial.first().history_user_id, self.usuario.pk)

    def test_h_servidor_apagado_deteccion_tardia(self):
        self.now.return_value = DAY2
        request = RequestFactory().get('/')
        request.user, request.empresa = self.usuario, self.empresa
        DailyCashMiddleware(lambda r: None)(request)
        self.sesion.refresh_from_db()
        cierre_local = timezone.localtime(self.sesion.fecha_cierre)
        self.assertEqual(cierre_local.isoformat(), '2026-10-02T23:59:00-05:00')
        self.assertEqual(self.sesion.cierre_automatico_detectado_en, DAY2)
        self.assertIsNone(self.sesion.efectivo_contado)
        self.assertIsNone(self.sesion.diferencia)

    def test_i_aislamiento_entre_empresas(self):
        with transaction.atomic(), self.assertRaises(ValueError):
            validar_sesion_actual(self.sesion, self.otro_usuario, self.otra)
        self.assertIsNone(caja_abierta_de(self.usuario, self.otra))

    def test_movimiento_rechazado_en_caja_vencida(self):
        self.now.return_value = DAY2
        with self.assertRaises(ValueError):
            CashMovement.objects.create(sesion=self.sesion, usuario=self.usuario, tipo='ingreso', concepto='Inválido', valor=10)
        self.assertFalse(self.sesion.movimientos.exists())

    def test_venta_rechazada_en_caja_vencida_incluso_no_efectivo(self):
        self.now.return_value = DAY2
        with self.assertRaises(ValueError):
            Sale.objects.create(empresa=self.empresa, cliente=self.cliente, vendedor=self.usuario,
                                sesion_caja=self.sesion, metodo_pago='transferencia', total=100)

    def test_cierre_cero_es_conteo_real(self):
        cerrar_caja(self.sesion, arqueo(), usuario=self.usuario)
        self.assertEqual(self.sesion.efectivo_contado, 0)
        self.assertEqual(self.sesion.diferencia, -250000)

    def test_cierre_sobrante(self):
        cerrar_caja(self.sesion, arqueo(**{'100000': 3}), usuario=self.usuario)
        self.assertEqual(self.sesion.diferencia, 50000)

    def test_expiracion_idempotente_conserva_movimientos(self):
        CashMovement.objects.create(sesion=self.sesion, usuario=self.usuario, tipo='ingreso', concepto='Ingreso', valor=100)
        self.now.return_value = DAY2
        expirar_sesiones(self.empresa)
        n = self.sesion.historial.count()
        expirar_sesiones(self.empresa)
        self.assertEqual(self.sesion.historial.count(), n)
        self.assertEqual(self.sesion.movimientos.count(), 1)

    def test_formularios_rechazan_negativos_decimales_y_ausentes(self):
        for clase in (CashSessionOpenForm, CashSessionCloseForm):
            for valor in ('-1', '1.0', '1.5', 'abc', ''):
                data = {f'cantidad_{d}': '0' for d in DENOMINACIONES}
                data['cantidad_1000'] = valor
                self.assertFalse(clase(data).is_valid(), (clase, valor))
            self.assertFalse(clase({'saldo_inicial': 10000}).is_valid())

    def test_cierre_por_total_directo_guarda_diferencia_sin_denominaciones(self):
        for total in ('', '-1', '10.001', '10000000000', 'NaN'):
            self.assertFalse(CashSessionCloseForm({
                'modo_arqueo': 'directo', 'total_efectivo': total,
            }).is_valid())

        form = CashSessionCloseForm({
            'modo_arqueo': 'directo', 'total_efectivo': '240000.50',
        })
        self.assertTrue(form.is_valid(), form.errors)
        cerrar_caja(self.sesion, form.cantidades, usuario=self.usuario, total_directo=form.total)
        self.assertEqual(self.sesion.efectivo_esperado, Decimal('250000'))
        self.assertEqual(self.sesion.efectivo_contado, Decimal('240000.50'))
        self.assertEqual(self.sesion.diferencia, Decimal('-9999.50'))
        self.assertEqual(self.sesion.cierre_denominaciones, {})

    def test_total_post_manipulado_no_se_utiliza(self):
        data = {f'cantidad_{d}': '0' for d in DENOMINACIONES}
        data.update(cantidad_1000='5', saldo_inicial='999999')
        form = CashSessionOpenForm(data)
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.save(commit=False).saldo_inicial, 5000)

    def test_permiso_revocado(self):
        self.usuario.role = 'tecnico'
        self.usuario.save()
        with self.assertRaises(ValueError):
            CashMovement.objects.create(sesion=self.sesion, usuario=self.usuario, tipo='ingreso', concepto='Sin permiso', valor=1)

    def test_modulo_desactivado_bloquea_venta(self):
        EmpresaModulo.objects.filter(empresa=self.empresa, modulo=self.modulo).update(activo=False)
        with self.assertRaises(ValueError):
            self.venta()

    def test_zona_horaria_de_empresa(self):
        self.now.return_value = datetime(2026, 10, 3, 2, tzinfo=dt_timezone.utc)
        self.assertEqual(fecha_operacion(self.empresa).isoformat(), '2026-10-02')

    def test_caja_futura_no_activa(self):
        CashSession.objects.filter(pk=self.sesion.pk).update(business_date=datetime(2026, 10, 4).date())
        self.assertIsNone(caja_abierta_de(self.usuario, self.empresa))

    def test_movimiento_ajax_url_de_otra_empresa(self):
        from django.http import Http404
        request = RequestFactory().post('/caja/')
        request.user, request.empresa, request.rol_en_empresa = self.otro_usuario, self.otra, 'cajero'
        with self.assertRaises(Http404):
            movement_create(request, self.sesion.pk)

    def test_detalle_url_de_otra_empresa(self):
        from django.http import Http404
        request = RequestFactory().get('/caja/')
        request.user, request.empresa, request.rol_en_empresa = self.otro_usuario, self.otra, 'cajero'
        with self.assertRaises(Http404):
            session_detail(request, self.sesion.pk)

    def test_apertura_ajax_calcula_y_asigna_fecha(self):
        cerrar_caja(self.sesion, arqueo(), usuario=self.usuario)
        data = {f'cantidad_{d}': '0' for d in DENOMINACIONES}
        data.update(cantidad_500='2', saldo_inicial='99999')
        request = RequestFactory().post('/caja/abrir/', data)
        request.user, request.empresa, request.rol_en_empresa = self.usuario, self.empresa, 'cajero'
        response = cash_open(request)
        self.assertEqual(response.status_code, 200)
        actual = caja_abierta_de(self.usuario, self.empresa)
        self.assertEqual(actual.saldo_inicial, 1000)
        self.assertEqual(actual.business_date.isoformat(), '2026-10-02')

    def test_pago_rechazado_al_dia_siguiente(self):
        from company.models import PaymentMethod
        from sales.models import SalePayment
        venta = self.venta()
        self.now.return_value = DAY2
        with self.assertRaisesMessage(ValueError, 'CAJA CERRADA'):
            SalePayment(venta=venta, valor=100).save()

    def test_sesion_cerrada_no_recibe_movimientos(self):
        cerrar_caja(self.sesion, arqueo(), usuario=self.usuario)
        with self.assertRaisesMessage(ValueError, 'CAJA CERRADA'):
            CashMovement.objects.create(sesion=self.sesion, usuario=self.usuario, tipo='ingreso', concepto='Después', valor=1)

    def test_corte_2359_invalida_sesion(self):
        self.now.return_value = datetime(2026, 10, 3, 4, 59, tzinfo=dt_timezone.utc)  # 23:59 Bogotá
        self.assertIsNone(caja_abierta_de(self.usuario, self.empresa))

    def test_medianoche_exacta_invalida_sesion(self):
        self.now.return_value = datetime(2026, 10, 3, 5, tzinfo=dt_timezone.utc)
        self.assertIsNone(caja_abierta_de(self.usuario, self.empresa))

    def test_antes_de_medianoche_sigue_activa(self):
        self.now.return_value = datetime(2026, 10, 3, 4, 58, 59, tzinfo=dt_timezone.utc)  # 23:58:59 Bogotá
        self.assertEqual(caja_abierta_de(self.usuario, self.empresa).pk, self.sesion.pk)

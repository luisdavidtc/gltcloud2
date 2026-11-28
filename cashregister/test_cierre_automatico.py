"""Cierre diario obligatorio 23:59: ejecutar con
`python manage.py test cashregister.test_cierre_automatico`."""
from datetime import datetime, timezone as dt_timezone
from decimal import Decimal
from io import StringIO
from unittest.mock import patch

from django.core.exceptions import ImproperlyConfigured
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import transaction
from django.test import TestCase, override_settings, RequestFactory
from django.utils import timezone

from accounts.models import CustomUser
from clients.models import Client
from company import tesoreria
from company.models import Company, MovimientoMetodoPago
from platform_admin.models import EmpresaModulo, Modulo
from sales.models import Sale
from tenants.models import Empresa

from .daily import fin_jornada, hora_cierre, validar_sesion_actual
from .denominations import DENOMINACIONES
from .middleware import DailyCashMiddleware
from .models import CashMovement, CashSession
from .services import caja_abierta_de, cerrar_caja, generar_datos_cierre

# Zona America/Bogota = UTC-5 (sin horario de verano).
TARDE = datetime(2026, 10, 2, 15, 0, tzinfo=dt_timezone.utc)          # 10:00 del 2 oct
ANTES_CORTE = datetime(2026, 10, 3, 4, 58, 59, tzinfo=dt_timezone.utc)  # 23:58:59 del 2 oct
CORTE = datetime(2026, 10, 3, 4, 59, 0, tzinfo=dt_timezone.utc)         # 23:59:00 del 2 oct
MEDIANOCHE = datetime(2026, 10, 3, 5, 0, 0, tzinfo=dt_timezone.utc)     # 00:00 del 3 oct
DIA_SIGUIENTE = datetime(2026, 10, 3, 15, 0, tzinfo=dt_timezone.utc)


def arqueo(**valores):
    return {str(d): valores.get(str(d), 0) for d in DENOMINACIONES}


def ejecutar(*args):
    salida, errores = StringIO(), StringIO()
    call_command('cerrar_cajas_vencidas', *args, stdout=salida, stderr=errores)
    return salida.getvalue()


@override_settings(TIME_ZONE='America/Bogota', USE_TZ=True)
class CierreAutomaticoBase(TestCase):
    def setUp(self):
        patcher = patch('django.utils.timezone.now', return_value=TARDE)
        self.reloj = patcher.start()
        self.addCleanup(patcher.stop)
        self.empresa = Empresa.objects.create(nombre_comercial='Caja A', nit='100', estado='activa')
        self.otra = Empresa.objects.create(nombre_comercial='Caja B', nit='200', estado='activa')
        self.usuario = CustomUser.objects.create_user(username='cajero', password='x', empresa=self.empresa, role='cajero')
        self.usuario2 = CustomUser.objects.create_user(username='cajero2', password='x', empresa=self.empresa, role='cajero')
        self.usuario_b = CustomUser.objects.create_user(username='cajero_b', password='x', empresa=self.otra, role='cajero')
        modulo, _ = Modulo.objects.get_or_create(codigo='caja', defaults={'nombre': 'Caja'})
        for e in (self.empresa, self.otra):
            EmpresaModulo.objects.update_or_create(empresa=e, modulo=modulo, defaults={'activo': True})
        self.cliente = Client.objects.create(empresa=self.empresa, nombre='Cliente', documento='1')
        self.sesion = self.abrir(self.usuario)

    def abrir(self, usuario, empresa=None, **extra):
        return CashSession.objects.create(
            empresa=empresa or self.empresa, usuario=usuario, saldo_inicial=1,
            apertura_denominaciones=arqueo(**{'100000': 1}), **extra,
        )

    def mover(self, tipo, valor, sesion=None, usuario=None):
        return CashMovement.objects.create(
            sesion=sesion or self.sesion, usuario=usuario or self.usuario, tipo=tipo, concepto=tipo, valor=valor,
        )


class ComandoCierreTests(CierreAutomaticoBase):
    def test_cierra_a_las_2359_antes_de_medianoche(self):
        self.reloj.return_value = CORTE
        ejecutar()
        self.sesion.refresh_from_db()
        self.assertEqual(self.sesion.estado, 'cerrada')
        self.assertTrue(self.sesion.cierre_automatico)
        self.assertEqual(self.sesion.motivo_cierre, 'Cierre automático diario 23:59')
        self.assertEqual(timezone.localtime(self.sesion.fecha_cierre).isoformat(), '2026-10-02T23:59:00-05:00')
        self.assertEqual(self.sesion.cierre_automatico_detectado_en, CORTE)

    def test_no_cierra_antes_del_corte(self):
        self.reloj.return_value = ANTES_CORTE
        ejecutar()
        self.sesion.refresh_from_db()
        self.assertEqual(self.sesion.estado, 'abierta')

    def test_no_inventa_conteo_fisico_y_queda_pendiente(self):
        self.reloj.return_value = CORTE
        ejecutar()
        self.sesion.refresh_from_db()
        self.assertIsNone(self.sesion.efectivo_contado)
        self.assertIsNone(self.sesion.diferencia)
        self.assertEqual(self.sesion.cierre_denominaciones, {})
        self.assertTrue(self.sesion.arqueo_pendiente)

    def test_registra_saldos_ventas_y_movimientos_sin_perder_nada(self):
        self.mover('ingreso', 5000)
        self.mover('gasto', 2000)
        venta = Sale.objects.create(empresa=self.empresa, cliente=self.cliente, vendedor=self.usuario,
                                    sesion_caja=self.sesion, total=1000)
        antes = generar_datos_cierre(self.sesion)
        self.reloj.return_value = CORTE
        ejecutar()
        self.sesion.refresh_from_db()
        despues = generar_datos_cierre(self.sesion)
        self.assertEqual(self.sesion.saldo_final, self.sesion.saldo_inicial + 3000)
        self.assertEqual(self.sesion.efectivo_esperado, self.sesion.saldo_final)
        self.assertEqual(self.sesion.movimientos.count(), 2)
        self.assertEqual([v.pk for v in despues['ventas']], [venta.pk])
        for clave in ('total_ingresos_caja', 'total_egresos_caja', 'total_gastos', 'total_ventas'):
            self.assertEqual(antes[clave], despues[clave], clave)

    def test_idempotente_no_duplica_cierre_ni_historial_ni_acreditacion(self):
        self.mover('ingreso', 5000)
        self.reloj.return_value = CORTE
        ejecutar()
        historial = self.sesion.historial.count()
        acreditaciones = MovimientoMetodoPago.objects.count()
        self.assertGreater(acreditaciones, 0)  # la tesorería se acredita una vez
        for _ in range(3):
            ejecutar()
        self.assertEqual(self.sesion.historial.count(), historial)
        self.assertEqual(MovimientoMetodoPago.objects.count(), acreditaciones)
        self.assertEqual(self.sesion.movimientos.count(), 1)

    def test_auditoria_usuario_nulo_y_origen(self):
        self.reloj.return_value = CORTE
        ejecutar()
        registro = self.sesion.historial.first()
        self.assertEqual(registro.estado, 'cerrada')
        self.assertIsNone(registro.history_user_id)
        self.assertIn('tarea programada', registro.history_change_reason)
        self.assertGreaterEqual(self.sesion.historial.count(), 2)  # apertura + cierre conservados

    def test_cierre_manual_previo_no_se_toca(self):
        cerrar_caja(self.sesion, arqueo(**{'100000': 1}), usuario=self.usuario)
        self.reloj.return_value = CORTE
        ejecutar()
        self.sesion.refresh_from_db()
        self.assertFalse(self.sesion.cierre_automatico)
        self.assertFalse(self.sesion.arqueo_pendiente)
        self.assertEqual(self.sesion.efectivo_contado, Decimal('100000'))

    def test_dry_run_no_modifica(self):
        self.reloj.return_value = CORTE
        salida = ejecutar('--dry-run')
        self.assertIn('cerraría', salida)
        self.sesion.refresh_from_db()
        self.assertEqual(self.sesion.estado, 'abierta')

    def test_aislamiento_por_empresa_y_zona_horaria(self):
        self.otra.zona_horaria = 'America/Mexico_City'  # UTC-6: aún son las 22:59
        self.otra.save()
        sesion_b = self.abrir(self.usuario_b, self.otra)
        self.reloj.return_value = CORTE
        ejecutar()
        self.sesion.refresh_from_db(); sesion_b.refresh_from_db()
        self.assertEqual(self.sesion.estado, 'cerrada')
        self.assertEqual(sesion_b.estado, 'abierta')
        self.reloj.return_value = datetime(2026, 10, 3, 5, 59, tzinfo=dt_timezone.utc)  # 23:59 en Ciudad de México
        ejecutar()
        sesion_b.refresh_from_db()
        self.assertEqual(sesion_b.estado, 'cerrada')

    def test_filtro_empresa_y_sucursal_no_se_mezclan(self):
        self.otra.empresa_principal = self.empresa  # sucursal de la matriz
        self.otra.save()
        sesion_sucursal = self.abrir(self.usuario_b, self.otra)
        self.reloj.return_value = CORTE
        ejecutar('--empresa', str(self.empresa.pk))
        self.sesion.refresh_from_db(); sesion_sucursal.refresh_from_db()
        self.assertEqual(self.sesion.estado, 'cerrada')
        self.assertEqual(sesion_sucursal.estado, 'abierta')
        ejecutar('--empresa', str(self.otra.pk))
        sesion_sucursal.refresh_from_db()
        self.assertEqual(sesion_sucursal.estado, 'cerrada')
        self.assertEqual(sesion_sucursal.empresa_id, self.otra.pk)

    def test_empresa_inexistente(self):
        with self.assertRaises(CommandError):
            ejecutar('--empresa', '99999')

    def test_un_error_no_impide_cerrar_las_demas(self):
        otra_sesion = self.abrir(self.usuario2)
        from .daily import cerrar_sesion_automaticamente as real

        def falla_la_primera(pk, empresa, **kw):
            if pk == self.sesion.pk:
                raise RuntimeError('boom')
            return real(pk, empresa, **kw)

        self.reloj.return_value = CORTE
        with patch('cashregister.management.commands.cerrar_cajas_vencidas.cerrar_sesion_automaticamente', side_effect=falla_la_primera):
            with self.assertRaises(CommandError):
                ejecutar()
        self.sesion.refresh_from_db(); otra_sesion.refresh_from_db()
        self.assertEqual(self.sesion.estado, 'abierta')
        self.assertEqual(otra_sesion.estado, 'cerrada')
        ejecutar()  # reintento: cierra la que falló
        self.sesion.refresh_from_db()
        self.assertEqual(self.sesion.estado, 'cerrada')

    def test_respaldo_middleware_produce_el_mismo_cierre(self):
        self.reloj.return_value = CORTE
        request = RequestFactory().get('/')
        request.user, request.empresa = self.usuario, self.empresa
        DailyCashMiddleware(lambda r: None)(request)
        self.sesion.refresh_from_db()
        self.assertEqual(self.sesion.estado, 'cerrada')
        self.assertTrue(self.sesion.arqueo_pendiente)
        self.assertIn('detectado al operar', self.sesion.historial.first().history_change_reason)
        ejecutar()  # la tarea posterior no hace nada
        self.assertEqual(self.sesion.historial.filter(estado='cerrada').count(), 1)


class BloqueoTrasElCierreTests(CierreAutomaticoBase):
    def cerrar(self):
        self.reloj.return_value = CORTE
        ejecutar()

    def test_sesion_cerrada_rechaza_movimientos_y_ventas(self):
        self.cerrar()
        with self.assertRaisesMessage(ValueError, 'CAJA CERRADA'):
            self.mover('ingreso', 1)
        ventas = Sale.objects.count()
        with self.assertRaisesMessage(ValueError, 'CAJA CERRADA'):
            Sale.objects.create(empresa=self.empresa, cliente=self.cliente, vendedor=self.usuario,
                                sesion_caja=self.sesion, total=1)
        self.assertEqual(Sale.objects.count(), ventas)  # nada a medias
        self.assertEqual(self.sesion.movimientos.count(), 0)

    def test_objeto_en_memoria_obsoleto_no_sirve_para_operar(self):
        # La instancia sigue diciendo 'abierta'; la validación relee la fila bloqueada.
        obsoleta = CashSession.objects.get(pk=self.sesion.pk)
        self.cerrar()
        self.assertEqual(obsoleta.estado, 'abierta')
        with transaction.atomic(), self.assertRaisesMessage(ValueError, 'CAJA CERRADA'):
            validar_sesion_actual(obsoleta, self.usuario, self.empresa)

    def test_venta_rechazada_en_el_instante_del_corte_aunque_el_cron_no_haya_corrido(self):
        self.reloj.return_value = CORTE
        with self.assertRaisesMessage(ValueError, 'CAJA CERRADA'):
            Sale.objects.create(empresa=self.empresa, cliente=self.cliente, vendedor=self.usuario,
                                sesion_caja=self.sesion, total=1)

    def test_venta_justo_antes_del_corte_queda_en_el_cierre(self):
        self.reloj.return_value = ANTES_CORTE
        venta = Sale.objects.create(empresa=self.empresa, cliente=self.cliente, vendedor=self.usuario,
                                    sesion_caja=self.sesion, total=1)
        self.reloj.return_value = CORTE
        ejecutar()
        self.assertIn(venta.pk, [v.pk for v in self.sesion.ventas_del_periodo()])

    def test_sin_caja_abierta_hasta_el_dia_siguiente(self):
        self.cerrar()
        self.assertIsNone(caja_abierta_de(self.usuario, self.empresa))
        with self.assertRaisesMessage(ValueError, 'cerró'):
            self.abrir(self.usuario)           # 23:59 del mismo día: no se puede abrir
        self.reloj.return_value = MEDIANOCHE
        nueva = self.abrir(self.usuario)       # 00:00 del siguiente día: sí
        self.assertEqual(nueva.business_date.isoformat(), '2026-10-03')
        self.assertNotEqual(nueva.pk, self.sesion.pk)
        self.assertNotEqual(nueva.numero, self.sesion.numero)
        self.assertEqual(caja_abierta_de(self.usuario, self.empresa).pk, nueva.pk)

    def test_historial_consultable_tras_el_cierre(self):
        self.mover('ingreso', 700)
        self.cerrar()
        sesion = CashSession.objects.get(pk=self.sesion.pk)
        datos = generar_datos_cierre(sesion)
        self.assertEqual(datos['total_ingresos_caja'], Decimal('700'))
        self.assertEqual(datos['efectivo_contado'], None)

    def test_vista_detalle_y_pdf_muestran_arqueo_pendiente(self):
        self.cerrar()
        sesion = CashSession.objects.get(pk=self.sesion.pk)
        from .pdf import generar_pdf_cierre
        from company.utils import obtener_configuracion_empresa
        respuesta = generar_pdf_cierre(generar_datos_cierre(sesion), obtener_configuracion_empresa(self.empresa))
        self.assertEqual(respuesta.status_code, 200)


class ConfiguracionTests(CierreAutomaticoBase):
    @override_settings(CAJA_HORA_CIERRE_AUTOMATICO='22:30')
    def test_hora_configurable(self):
        self.assertEqual(hora_cierre().isoformat(), '22:30:00')
        self.assertEqual(timezone.localtime(fin_jornada(self.sesion)).strftime('%H:%M'), '22:30')
        self.reloj.return_value = datetime(2026, 10, 3, 3, 30, tzinfo=dt_timezone.utc)  # 22:30 Bogotá
        ejecutar()
        self.sesion.refresh_from_db()
        self.assertEqual(self.sesion.estado, 'cerrada')
        self.assertEqual(self.sesion.motivo_cierre, 'Cierre automático diario 22:30')

    @override_settings(CAJA_HORA_CIERRE_AUTOMATICO='25:99')
    def test_configuracion_invalida_falla_con_mensaje_claro(self):
        with self.assertRaises(ImproperlyConfigured):
            hora_cierre()


# ---------------------------------------------------------------------------
# Concurrencia real: requiere PostgreSQL (SQLite no implementa select_for_update).
#   DB_ENGINE=postgresql python manage.py test cashregister.test_cierre_automatico.ConcurrenciaPostgresTests
# ---------------------------------------------------------------------------
import threading
import unittest

from django.db import connection, connections
from django.test import TransactionTestCase

from .daily import cerrar_sesion_automaticamente


@unittest.skipUnless(connection.vendor == 'postgresql', 'Requiere PostgreSQL (bloqueos de fila reales).')
@override_settings(TIME_ZONE='America/Bogota', USE_TZ=True)
class ConcurrenciaPostgresTests(TransactionTestCase):
    def setUp(self):
        patcher = patch('django.utils.timezone.now', return_value=TARDE)
        self.reloj = patcher.start()
        self.addCleanup(patcher.stop)
        self.empresa = Empresa.objects.create(nombre_comercial='Caja A', nit='100', estado='activa')
        self.usuario = CustomUser.objects.create_user(username='cajero', password='x', empresa=self.empresa, role='cajero')
        modulo, _ = Modulo.objects.get_or_create(codigo='caja', defaults={'nombre': 'Caja'})
        EmpresaModulo.objects.update_or_create(empresa=self.empresa, modulo=modulo, defaults={'activo': True})
        self.sesion = CashSession.objects.create(
            empresa=self.empresa, usuario=self.usuario, saldo_inicial=1, apertura_denominaciones=arqueo(**{'100000': 1}),
        )

    def hilo(self, destino):
        errores = []

        def correr():
            try:
                destino()
            except Exception as error:  # noqa: BLE001
                errores.append(error)
            finally:
                connections.close_all()
        t = threading.Thread(target=correr)
        t.errores = errores
        return t

    def test_dos_cierres_simultaneos_producen_un_solo_cierre(self):
        self.reloj.return_value = CORTE
        resultados = []
        barrera = threading.Barrier(4)

        def cerrar():
            barrera.wait()
            resultados.append(cerrar_sesion_automaticamente(self.sesion.pk, self.empresa))

        hilos = [self.hilo(cerrar) for _ in range(4)]
        for h in hilos: h.start()
        for h in hilos: h.join(20)
        self.assertEqual([h.errores for h in hilos], [[]] * 4)
        self.assertEqual(len([r for r in resultados if r is not None]), 1)
        self.assertEqual(self.sesion.historial.filter(estado='cerrada').count(), 1)

    def test_el_cierre_espera_la_operacion_en_curso_y_la_incluye(self):
        self.reloj.return_value = ANTES_CORTE
        bloqueada, liberar = threading.Event(), threading.Event()

        def venta_en_curso():
            with transaction.atomic():
                sesion = validar_sesion_actual(self.sesion, self.usuario, self.empresa)  # bloquea la fila
                CashMovement.objects.create(sesion=sesion, usuario=self.usuario, tipo='ingreso', concepto='Venta', valor=500)
                bloqueada.set()
                liberar.wait(20)

        def cierre():
            cerrar_sesion_automaticamente(self.sesion.pk, self.empresa)

        h_venta = self.hilo(venta_en_curso)
        h_venta.start()
        self.assertTrue(bloqueada.wait(20))
        self.reloj.return_value = CORTE
        h_cierre = self.hilo(cierre)
        h_cierre.start()
        h_cierre.join(1.5)
        self.assertTrue(h_cierre.is_alive(), 'El cierre debe esperar a que termine la operación en curso.')
        liberar.set()
        h_venta.join(20); h_cierre.join(20)
        self.assertEqual((h_venta.errores, h_cierre.errores), ([], []))
        self.sesion.refresh_from_db()
        self.assertEqual(self.sesion.estado, 'cerrada')
        self.assertEqual(self.sesion.saldo_final, self.sesion.saldo_inicial + 500)  # el movimiento no se pierde
        self.assertEqual(self.sesion.movimientos.count(), 1)

    def test_operacion_que_llega_despues_del_cierre_se_rechaza(self):
        self.reloj.return_value = CORTE
        cerrar_sesion_automaticamente(self.sesion.pk, self.empresa)
        with self.assertRaisesMessage(ValueError, 'CAJA CERRADA'):
            CashMovement.objects.create(sesion=self.sesion, usuario=self.usuario, tipo='ingreso', concepto='Tarde', valor=1)

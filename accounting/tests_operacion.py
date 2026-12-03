from datetime import timedelta
from decimal import Decimal
from io import BytesIO

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from openpyxl import load_workbook

from cashregister.denominations import DENOMINACIONES
from cashregister.models import CashSession
from clients.models import Client
from company.models import Company, MovimientoMetodoPago
from platform_admin.models import EmpresaModulo, Modulo
from sales.models import Sale, SalePayment
from tenants.models import Empresa

from . import integraciones, services, services_libros as libros, services_movimientos as mov
from .catalogo_archivo import exportar_plan, importar_plan
from .models import AsientoContable, CuentaContable, EstadoComprobante, IntegracionContable


class ContabilidadOperativaTests(TestCase):
    def setUp(self):
        self.empresa = Empresa.objects.create(nombre_comercial='Operación contable', nit='900001001', estado='activa')
        self.otra = Empresa.objects.create(nombre_comercial='Empresa aparte', nit='900001002', estado='activa')
        self.usuario = get_user_model().objects.create_user(
            username='usuario-contador', role='contador', empresa=self.empresa,
        )
        for codigo, nombre in (('contabilidad', 'Contabilidad'), ('caja', 'Caja')):
            modulo, _ = Modulo.objects.get_or_create(codigo=codigo, defaults={'nombre': nombre})
            EmpresaModulo.objects.update_or_create(empresa=self.empresa, modulo=modulo, defaults={'activo': True})
        self.client.force_login(self.usuario)
        session = self.client.session
        session['empresa_activa_id'] = self.empresa.pk
        session.save()
        self.hoy = timezone.localdate()
        self.ayer = self.hoy - timedelta(days=1)
        self.caja = self.cuenta('1105', 'Caja')
        self.ingresos = self.cuenta('4135', 'Ingresos')

    def test_dashboard_concilia_totales_y_actividad_de_la_empresa(self):
        from clients.models import ClienteEmpresa
        from nomina.models import Empleado, EstadoLiquidacion, Liquidacion, PeriodoNomina
        from providers.models import Proveedor
        from purchases.models import Compra, CuentaPorPagar

        cliente = Client.objects.create(empresa=self.empresa, nombre='Cliente', documento='CT-1')
        ClienteEmpresa.objects.update_or_create(
            empresa=self.empresa, cliente=cliente, defaults={'saldo_utilizado': Decimal('25'), 'activo': True},
        )
        vendedor = get_user_model().objects.create_user('vendedor-contable', empresa=self.empresa, role='vendedor')
        sesion = CashSession.objects.create(
            empresa=self.empresa, usuario=vendedor, saldo_inicial=0,
            apertura_denominaciones={str(denominacion): 0 for denominacion in DENOMINACIONES},
        )
        Sale.objects.create(empresa=self.empresa, cliente=cliente, vendedor=vendedor, sesion_caja=sesion, total=150)
        proveedor = Proveedor.objects.create(empresa=self.empresa, razon_social='Proveedor local', nit='PROV-1')
        compra = Compra.objects.create(empresa=self.empresa, proveedor=proveedor, total=80,
                                       estado=Compra.Estado.CONFIRMADA, forma_pago=Compra.FormaPago.CREDITO)
        CuentaPorPagar.objects.create(compra=compra, valor_total=80, saldo_pendiente=60)
        proveedor_externo = Proveedor.objects.create(empresa=self.otra, razon_social='Proveedor externo', nit='PROV-2')
        Compra.objects.create(empresa=self.otra, proveedor=proveedor_externo, total=900,
                              estado=Compra.Estado.CONFIRMADA)
        periodo = PeriodoNomina.objects.create(empresa=self.empresa, anio=self.hoy.year, mes=self.hoy.month,
                                              fecha_inicio=self.hoy, fecha_fin=self.hoy)
        empleado = Empleado.objects.create(empresa=self.empresa, documento='N-1', nombres='Dato privado', apellidos='Empleado')
        Liquidacion.objects.create(empresa=self.empresa, periodo=periodo, empleado=empleado, neto_pagar=200,
                                   estado=EstadoLiquidacion.PAGADA, fecha_pago=self.hoy)

        respuesta = self.client.get(reverse('accounting:dashboard'))
        self.assertContains(respuesta, 'Actividad reciente')
        self.assertContains(respuesta, 'Proveedor local')
        self.assertContains(respuesta, 'Pago de nómina')
        self.assertNotContains(respuesta, 'Dato privado')
        self.assertNotContains(respuesta, 'Proveedor externo')
        self.assertEqual([kpi[1] for kpi in respuesta.context['kpis']], [150, 25, 60])
        self.assertEqual({fila['estado'] for fila in respuesta.context['actividad']}, {'Completado', 'Pendiente', 'Pagado'})

    def cuenta(self, codigo, nombre, padre=None, movimiento=True):
        return services.crear_cuenta(self.empresa, self.usuario, {
            'codigo': codigo, 'nombre': nombre, 'padre': str(padre.pk) if padre else '',
            'acepta_movimiento': movimiento,
        })

    def partidas(self, valor='100'):
        return [{'cuenta': self.caja.pk, 'debito': valor}, {'cuenta': self.ingresos.pk, 'credito': valor}]

    def test_catalogo_csv_importa_jerarquia_con_idempotencia(self):
        padre = self.cuenta('2', 'Pasivo', movimiento=False)
        self.cuenta('2205', 'Proveedores', padre)
        archivo = exportar_plan(self.empresa).content
        for cantidades in ((4, 0), (0, 4)):
            datos = SimpleUploadedFile('catalogo.csv', archivo)
            self.assertEqual(importar_plan(self.otra, self.usuario, datos), cantidades)
        hija = CuentaContable.objects.get(empresa=self.otra, codigo='2205')
        self.assertEqual(hija.padre.codigo, '2')
        self.assertEqual(hija.nivel, 2)
        url = reverse('accounting:plan_cuentas')
        self.assertContains(self.client.get(url, {'cuenta': padre.pk, 'panel': 'historial'}), 'Pasivo')
        self.assertContains(self.client.get(url, {'cuenta': padre.pk, 'panel': 'hijos'}), 'Proveedores')

    def test_edita_borrador_contabiliza_y_anula_sin_distorsionar_libros(self):
        comprobante = mov.crear_comprobante(
            self.empresa, self.usuario, tipo='diario', fecha=self.ayer, concepto='Borrador',
            lineas=self.partidas()[:1], contabilizar=False,
        )
        self.assertEqual(comprobante.estado, EstadoComprobante.BORRADOR)
        with self.assertRaises(ValueError):
            mov.contabilizar_comprobante(comprobante, self.usuario)
        self.assertFalse(AsientoContable.objects.filter(empresa=self.empresa).exists())
        comprobante = mov.editar_comprobante(
            comprobante, self.usuario, fecha=self.ayer, concepto='Corregido',
            lineas=self.partidas('220'), contabilizar=True,
        )
        self.assertEqual(comprobante.asiento.total_debito, Decimal('220'))
        self.assertEqual(comprobante.asiento.total_credito, Decimal('220'))
        self.assertEqual(mov.contabilizar_comprobante(comprobante, self.usuario).asiento_id, comprobante.asiento_id)
        with self.assertRaisesMessage(ValueError, 'Solo se pueden editar'):
            mov.editar_comprobante(
                comprobante, self.usuario, fecha=self.hoy, concepto='Cambio',
                lineas=self.partidas(), contabilizar=True,
            )
        services.desactivar_cuenta(self.caja)
        mov.anular_comprobante(comprobante, self.usuario)
        anterior = libros.libro_mayor_cuenta(self.empresa, self.caja, desde=self.ayer, hasta=self.ayer)
        actual = libros.libro_mayor_cuenta(self.empresa, self.caja, desde=self.ayer, hasta=self.hoy)
        self.assertEqual(anterior['saldo_final'], Decimal('220'))
        self.assertEqual(actual['saldo_final'], Decimal('0'))
        self.assertEqual(AsientoContable.objects.filter(empresa=self.empresa).count(), 2)

    def test_numeracion_y_tipos_se_configuran_por_empresa(self):
        datos = {}
        for tipo, prefijo in mov.PREFIJOS_COMPROBANTE.items():
            datos[f'prefijo_{tipo}'] = 'ERP' if tipo == 'diario' else prefijo
            datos[f'siguiente_{tipo}'] = '50'
            if tipo != 'nota':
                datos[f'activo_{tipo}'] = '1'
        mov.configurar_numeracion_comprobantes(self.empresa, datos)
        comprobante = mov.crear_comprobante(
            self.empresa, self.usuario, tipo='diario', fecha=self.hoy,
            concepto='Numeración parametrizada', lineas=self.partidas(), contabilizar=False,
        )
        self.assertEqual(comprobante.numero_completo, 'ERP-000050')
        with self.assertRaisesMessage(ValueError, 'deshabilitado'):
            mov.crear_comprobante(
                self.empresa, self.usuario, tipo='nota', fecha=self.hoy,
                concepto='Tipo deshabilitado', lineas=self.partidas(), contabilizar=False,
            )

    def test_pendiente_se_puede_conciliar_con_un_asiento_manual_una_vez(self):
        evento = IntegracionContable.objects.create(
            empresa=self.empresa, fuente='sales.NotaVenta', origen_id=12,
        )
        asiento = mov.crear_asiento(
            self.empresa, self.usuario, fecha=self.hoy, concepto='Nota de venta', lineas=self.partidas(),
        )
        with self.assertRaises(ValueError):
            integraciones.vincular_asiento_manual(self.otra, evento.pk, asiento.numero)
        integraciones.vincular_asiento_manual(self.empresa, evento.pk, asiento.numero)
        evento.refresh_from_db()
        self.assertTrue(evento.procesada)
        self.assertEqual(evento.asiento_id, asiento.pk)
        with self.assertRaises(ValueError):
            integraciones.vincular_asiento_manual(self.empresa, evento.pk, asiento.numero)
        with self.assertRaisesMessage(ValueError, 'módulo de origen'):
            mov.anular_asiento(asiento, self.usuario)

    def test_importes_invalidos_no_se_guardan(self):
        for valor in ('NaN', 'Infinity', '0.001'):
            with self.subTest(valor=valor), self.assertRaises(ValueError):
                mov.crear_asiento(self.empresa, self.usuario, fecha=self.hoy, concepto='Inválido', lineas=self.partidas(valor))
        self.assertFalse(AsientoContable.objects.filter(empresa=self.empresa).exists())

    def test_reportes_y_saldos_iniciales_se_renderizan_y_exportan(self):
        mov.crear_asiento(self.empresa, self.usuario, fecha=self.hoy, concepto='Movimiento', lineas=self.partidas())
        for nombre in ('diario_general', 'libro_mayor', 'libro_mayor_cuenta', 'balance_prueba', 'balance_general', 'estado_resultados'):
            with self.subTest(nombre=nombre):
                args = [self.caja.pk] if nombre == 'libro_mayor_cuenta' else []
                url = reverse(f'accounting:{nombre}', args=args)
                self.assertContains(self.client.get(url), 'Exportar Excel')
                respuesta = self.client.get(url, {'exportar': 'xlsx'})
                self.assertEqual(respuesta.status_code, 200)
                libro = load_workbook(BytesIO(respuesta.content), read_only=True)
                self.assertEqual(libro.sheetnames, ['Movimientos', 'Resumen'])
                self.assertTrue(self.client.get(url, {'exportar': 'pdf'}).content.startswith(b'%PDF'))
        self.assertContains(self.client.get(reverse('accounting:saldos_iniciales')), 'Auxiliares operativos actuales')
        self.assertContains(self.client.get(reverse('accounting:configuracion') + '?tab=numeracion'), 'Guardar numeración')
        self.assertContains(self.client.get(reverse('accounting:comprobantes_crear')), 'Guardar borrador')

    def test_venta_y_banco_son_idempotentes_y_conservan_la_fuente(self):
        cfg = services.obtener_o_crear_config(self.empresa)
        cfg.inicio_integraciones = self.hoy
        cfg.cuenta_caja = self.caja
        cfg.cuenta_banco = self.caja
        cfg.cuenta_ingresos_ventas = self.ingresos
        cfg.save()
        cliente = Client.objects.create(empresa=self.empresa, nombre='Cliente', documento='1234567')
        metodo = Company.para_empresa(self.empresa).metodos_pago.create(nombre='Efectivo', afecta_caja=True)
        vendedor = get_user_model().objects.create_user(
            username='usuario-vendedor', empresa=self.empresa, role='vendedor',
        )
        sesion = CashSession.objects.create(
            empresa=self.empresa, usuario=vendedor, saldo_inicial=0,
            apertura_denominaciones={str(denominacion): 0 for denominacion in DENOMINACIONES},
        )
        with self.captureOnCommitCallbacks(execute=True):
            venta = Sale.objects.create(empresa=self.empresa, cliente=cliente, vendedor=vendedor, sesion_caja=sesion, total=100)
            SalePayment.objects.create(venta=venta, metodo_pago=metodo, valor=100)
        evento = IntegracionContable.objects.get(fuente='sales.Sale', origen_id=venta.pk)
        evento.refresh_from_db()
        self.assertTrue(evento.procesada, evento.error)
        integraciones.procesar(evento.pk)
        self.assertEqual(AsientoContable.objects.filter(empresa=self.empresa, origen_modelo='sales.Sale').count(), 1)

        banco = metodo.company.metodos_pago.create(nombre='Banco')
        with self.captureOnCommitCallbacks(execute=True):
            movimiento = MovimientoMetodoPago.objects.create(
                metodo=banco, fecha=self.hoy, tipo='ingreso', valor=10, concepto='Movimiento manual',
            )
        pendiente = IntegracionContable.objects.get(fuente='company.MovimientoMetodoPago', origen_id=movimiento.pk)
        self.assertFalse(pendiente.procesada)
        self.assertIn('Falta parametrizar', pendiente.error)
        cfg.cuentas_integraciones = {'puente_bancos': self.ingresos.pk}
        cfg.save(update_fields=['cuentas_integraciones'])
        integraciones.procesar(pendiente.pk)
        integraciones.procesar(pendiente.pk)
        self.assertEqual(AsientoContable.objects.filter(empresa=self.empresa, origen_modelo='company.MovimientoMetodoPago').count(), 1)

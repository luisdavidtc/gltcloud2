from decimal import Decimal
from io import BytesIO

from django.urls import reverse
from django.utils import timezone
from openpyxl import load_workbook

from cashregister.models import CashMovement, CashSession
from ingresos_egresos.models import CategoriaGasto, Gasto
from platform_admin.models import EmpresaModulo, Modulo
from providers.models import Proveedor
from purchases.models import Compra
from sales.tests_notas import BaseNotas


class ReportesGestionTests(BaseNotas):
    def setUp(self):
        super().setUp()
        modulo, _ = Modulo.objects.get_or_create(codigo='reportes', defaults={'nombre': 'Reportes'})
        EmpresaModulo.objects.update_or_create(empresa=self.matriz, modulo=modulo, defaults={'activo': True})
        self.url = reverse('reports:index')
        self.hoy = timezone.localdate().isoformat()

    def test_ventas_cobros_y_costos_reconocen_nota_de_credito(self):
        venta = self.vender_como_dueno(4)
        nota = self.nc(venta, 1)
        respuesta = self.client.get(self.url, {'periodo': 'dia', 'desde': self.hoy})
        self.assertContains(respuesta, 'Reportes de gestión')
        self.assertContains(respuesta, nota.numero)
        kpi = respuesta.context['kpi']
        self.assertEqual(kpi['facturas'], 1)
        self.assertEqual(kpi['unidades'], 3)
        self.assertEqual(kpi['ventas'], venta.total - nota.valor)
        self.assertEqual(kpi['cobros'], venta.total - nota.valor)
        self.assertEqual(kpi['costo'], venta.items.get().precio_compra * 3)
        self.assertEqual(kpi['bruta'], kpi['ventas'] - kpi['iva'] - kpi['costo'])

    def test_credito_separa_importe_facturado_y_recibido_y_exporta(self):
        self.vender_credito(4, abono=2000)
        filtros = {'periodo': 'dia', 'desde': self.hoy, 'detalle': 'cobros'}
        respuesta = self.client.get(self.url, filtros)
        self.assertEqual(respuesta.context['kpi']['ventas'], Decimal('8000'))
        self.assertEqual(respuesta.context['kpi']['cobros'], Decimal('2000'))
        csv = self.client.get(self.url, {**filtros, 'exportar': 'csv'})
        self.assertContains(csv, 'Pago en venta')
        self.assertNotContains(csv, '8000')
        excel = self.client.get(self.url, {**filtros, 'exportar': 'excel'})
        libro = load_workbook(BytesIO(excel.content), read_only=True)
        self.assertEqual(list(libro.active.values)[1][-1], 2000)
        pdf = self.client.get(self.url, {**filtros, 'exportar': 'pdf'})
        self.assertEqual(pdf.status_code, 200)
        self.assertTrue(pdf.content.startswith(b'%PDF'))

    def test_rechaza_parametros_fuera_del_alcance(self):
        respuesta = self.client.get(self.url, {'periodo': 'dia', 'desde': self.hoy, 'empresa': '9999999'})
        self.assertTrue(respuesta.context['formulario'].errors['empresa'])
        self.assertNotContains(respuesta, 'Exportar detalle')

    def test_metodo_filtra_el_pago_sin_recortar_el_importe_de_la_factura(self):
        self.vender_credito(4, abono=2000)
        respuesta = self.client.get(self.url, {
            'periodo': 'rango', 'desde': self.hoy, 'hasta': self.hoy,
            'metodo_pago': self.metodos['efectivo'].pk, 'usuario': self.dueno.pk, 'detalle': 'iva',
        })
        self.assertEqual(respuesta.context['kpi']['ventas'], Decimal(8000))
        self.assertEqual(respuesta.context['kpi']['cobros'], Decimal(2000))
        self.assertNotIn('Saldo estimado de IVA', dict(respuesta.context['resumen']))
        mensual = self.client.get(self.url)
        self.assertEqual(mensual.context['filtros']['desde'].day, 1)
        self.assertEqual(mensual.context['kpi']['ventas'], Decimal(8000))

    def test_operacion_usa_compras_confirmadas_y_no_duplica_gastos_de_caja(self):
        proveedor = Proveedor.objects.create(empresa=self.matriz, razon_social='Proveedor de prueba', nit='90909')
        for estado in (Compra.Estado.CONFIRMADA, Compra.Estado.BORRADOR):
            Compra.objects.create(empresa=self.matriz, proveedor=proveedor, estado=estado,
                                  fecha_confirmacion=timezone.now(), total=1190, iva_valor=190)
        movimiento = CashMovement.objects.create(sesion=self.sesion, usuario=self.dueno,
                                                 tipo=CashMovement.Tipo.GASTO, concepto='Arriendo', valor=100)
        categoria = CategoriaGasto.objects.create(empresa=self.matriz, nombre='Arriendo')
        Gasto.objects.create(
            empresa=self.matriz, categoria=categoria, descripcion='Arriendo', fecha=timezone.localdate(),
            metodo_pago=self.metodos['efectivo'], valor=100, movimiento_caja=movimiento,
        )
        CashSession.objects.filter(pk=self.sesion.pk).update(
            estado=CashSession.Estado.CERRADA, fecha_cierre=timezone.now(), diferencia=-50,
        )
        respuesta = self.client.get(self.url, {'periodo': 'dia', 'desde': self.hoy, 'detalle': 'ganancias'})
        kpi = respuesta.context['kpi']
        self.assertEqual(kpi['compras'], Decimal(1190))
        self.assertEqual(kpi['iva_saldo'], Decimal(-190))
        self.assertEqual(kpi['gastos'], Decimal(100))
        self.assertEqual(kpi['caja_egresos'], Decimal(100))
        self.assertEqual(kpi['neta'], Decimal(-100))
        self.assertEqual(kpi['cierres'], 1)
        self.assertEqual(kpi['diferencias'], Decimal(-50))

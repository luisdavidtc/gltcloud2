from decimal import Decimal

from django.contrib.auth import get_user_model
from django.http import QueryDict
from django.test import TestCase
from django.urls import reverse

from accounting.services import sembrar_plan_cuentas
from cashregister.denominations import DENOMINACIONES
from cashregister.models import CashSession
from clients.models import Client
from company import tesoreria
from company.models import Company, MovimientoMetodoPago
from creditos.services import registrar_abono
from inventory.models import Category, Product
from platform_admin.models import EmpresaModulo, Modulo
from sales.models import NotaVenta
from sales.notas import crear_nota_credito
from tenants.models import Empresa

from .comisiones import estado_comision, liquidar
from .models import LiquidacionComision, RepairOrder, RepairPart, TecnicoServicio


class ComisionServicioTests(TestCase):
    def setUp(self):
        self.empresa = Empresa.objects.create(nombre_comercial='Taller', nit='910100', estado='activa')
        self.usuario = get_user_model().objects.create_user(
            username='taller_admin', empresa=self.empresa, role='admin',
        )
        for codigo in ('caja', 'creditos', 'reparaciones', 'contabilidad'):
            modulo, _ = Modulo.objects.get_or_create(codigo=codigo, defaults={'nombre': codigo})
            EmpresaModulo.objects.update_or_create(
                empresa=self.empresa, modulo=modulo, defaults={'activo': True},
            )
        self.cliente = Client.objects.create(empresa=self.empresa, nombre='Cliente', documento='9110')
        self.sesion = CashSession.objects.create(
            empresa=self.empresa, usuario=self.usuario,
            apertura_denominaciones={str(denominacion): 0 for denominacion in DENOMINACIONES},
        )
        company = Company.para_empresa(self.empresa)
        tesoreria.asegurar_metodos_tesoreria(company)
        self.efectivo = company.metodos_pago.create(nombre='Efectivo', codigo='efectivo', afecta_caja=True)
        self.banco = company.metodos_pago.get(codigo='banco-bancolombia')
        tesoreria.registrar(self.banco, MovimientoMetodoPago.Tipo.INGRESO, 200000, 'Saldo inicial')
        sembrar_plan_cuentas(self.empresa, self.usuario)
        self.categoria = Category.objects.create(empresa=self.empresa, nombre='Pantallas')
        self.otra_categoria = Category.objects.create(empresa=self.empresa, nombre='Accesorios')
        self.tecnico = TecnicoServicio.objects.create(
            empresa=self.empresa, nombre='Técnico de prueba', porcentaje=30, categoria=self.categoria,
        )

    def orden(self, *, mano_obra=0, costo_directo=0):
        return RepairOrder.objects.create(
            empresa=self.empresa, cliente=self.cliente, tecnico_servicio=self.tecnico,
            equipo='Teléfono', falla_reportada='Pantalla rota',
            mano_obra=mano_obra, costo_directo=costo_directo, iva_porcentaje=0,
        )

    def repuesto(self, orden, categoria, codigo, precio, costo):
        producto = Product.objects.create(
            empresa=self.empresa, categoria=categoria, codigo=codigo, nombre=codigo,
            tipo_iva_venta='excluido', precio_compra=0,
        )
        disponibilidad = producto.para_empresa(self.empresa)
        disponibilidad.precio_compra = costo
        disponibilidad.save()
        RepairPart.objects.create(orden=orden, producto=producto, descripcion=codigo, precio_unitario=Decimal(precio))

    def test_credito_categoria_pago_y_descuento_en_liquidaciones_siguientes(self):
        orden = self.orden(costo_directo=10000)
        self.repuesto(orden, self.categoria, 'Pantalla', 150000, 50000)
        self.repuesto(orden, self.otra_categoria, 'Forro', 30000, 5000)
        venta = orden.facturar(self.usuario, credito_post=QueryDict(''))
        comision = orden.comision
        self.assertEqual(comision.base, Decimal('90000.00'))
        self.assertEqual(comision.valor, Decimal('27000.00'))
        self.assertEqual(estado_comision(comision), 'Pendiente de cobro')
        with self.assertRaisesMessage(ValueError, 'cambió de estado'):
            liquidar(self.empresa, self.usuario, self.tecnico.pk, {comision.pk}, self.banco.pk)

        registrar_abono(venta.credito, self.usuario, self.efectivo.pk, venta.total)
        self.client.force_login(self.usuario)
        sesion = self.client.session
        sesion['empresa_activa_id'] = self.empresa.pk
        sesion.save()
        pestana = self.client.get(reverse('accounts:user_list'), {'tab': 'tecnicos'})
        self.assertContains(pestana, self.tecnico.nombre)
        respuesta = self.client.post(reverse('repairs:pagar_comisiones', args=[self.tecnico.pk]), {
            'comision': [comision.pk], 'metodo': self.banco.pk,
        })
        pago = LiquidacionComision.objects.get()
        self.assertRedirects(respuesta, reverse('repairs:comprobante_comision', args=[pago.pk]),
                             fetch_redirect_response=False)
        self.assertEqual(pago.asiento.total_debito, Decimal('27000.00'))
        self.assertEqual(pago.asiento.total_credito, Decimal('27000.00'))
        self.assertEqual(pago.movimiento_banco.metodo_id, self.banco.pk)
        self.assertEqual(tesoreria.saldo(self.banco), Decimal('173000.00'))
        self.assertEqual(
            liquidar(self.empresa, self.usuario, self.tecnico.pk, {comision.pk}, self.banco.pk).pk, pago.pk,
        )

        crear_nota_credito(
            venta, self.usuario, {item.pk: item.cantidad for item in venta.items.all()},
            NotaVenta.Motivo.ERROR_FACTURACION, detalle='Anulación de la reparación',
            metodo=self.efectivo,
        )
        segunda = self.orden(mano_obra=50000)
        segunda.facturar(self.usuario)
        pago2 = liquidar(self.empresa, self.usuario, self.tecnico.pk, {segunda.comision.pk}, None)
        self.assertEqual(pago2.neto, 0)
        self.assertEqual(pago2.descuentos.get().valor, Decimal('15000.00'))
        self.assertIsNone(pago2.asiento_id)

        tercera = self.orden(mano_obra=60000)
        venta3 = tercera.facturar(self.usuario)
        self.assertEqual(venta3.items.get().producto.nombre, 'Reparación general')
        pago3 = liquidar(self.empresa, self.usuario, self.tecnico.pk, {tercera.comision.pk}, self.efectivo.pk)
        self.assertEqual(pago3.descuentos.get().valor, Decimal('12000.00'))
        self.assertEqual(pago3.movimiento_caja.sesion_id, self.sesion.pk)
        self.assertEqual(pago3.neto, Decimal('6000.00'))
        self.assertEqual(LiquidacionComision.objects.count(), 3)

        respuesta = self.client.get(reverse('repairs:comisiones'), {'tecnico': self.tecnico.pk})
        self.assertContains(respuesta, pago3.numero)
        respuesta = self.client.get(reverse('repairs:comprobante_comision', args=[pago3.pk]))
        self.assertEqual(respuesta.status_code, 200)
        self.assertEqual(respuesta['Content-Type'], 'application/pdf')
        self.assertIn('inline', respuesta['Content-Disposition'])
        self.assertTrue(respuesta.content.startswith(b'%PDF'))

    def test_error_de_saldo_no_registra_liquidacion_ni_marca_comisiones(self):
        orden = self.orden(mano_obra=1000000)
        orden.facturar(self.usuario)
        with self.assertRaisesMessage(ValueError, 'Saldo insuficiente'):
            liquidar(self.empresa, self.usuario, self.tecnico.pk, {orden.comision.pk}, self.banco.pk)
        orden.comision.refresh_from_db()
        self.assertIsNone(orden.comision.liquidacion_id)
        self.assertEqual(LiquidacionComision.objects.count(), 0)

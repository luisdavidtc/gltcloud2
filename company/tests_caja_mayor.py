"""CAJA MAYOR: traslado automático del efectivo neto de los cierres de caja,
descuento de gastos y retiros en efectivo, sin acreditar dos veces, con
trazabilidad y una caja mayor por empresa.
Ejecutar: python manage.py test company.tests_caja_mayor"""

from decimal import Decimal

from django.contrib.auth import get_user_model
from django.urls import reverse

from cashregister.models import CashMovement, CashSession
from cashregister.services import cerrar_caja, registrar_venta_en_caja
from clients.models import Client
from company import tesoreria
from company.models import Company, MovimientoMetodoPago
from sales.models import Sale, SalePayment

from .tests_tesoreria import M, TesoreriaBase, arqueo

CustomUser = get_user_model()


class CajaMayorTests(TesoreriaBase):
    def setUp(self):
        super().setUp()
        self.caja_mayor = self.metodo('caja-mayor')
        self.cliente = Client.objects.create(empresa=self.empresa, nombre='Cliente', documento='1')

    def abrir(self, usuario=None, base=100000):
        return CashSession.objects.create(
            empresa=self.empresa, usuario=usuario or self.cajero,
            apertura_denominaciones=arqueo(**{'100000': base // 100000}), saldo_inicial=0,
        )

    def vender(self, sesion, codigo, valor, vendedor=None):
        venta = Sale.objects.create(
            empresa=self.empresa, cliente=self.cliente, vendedor=vendedor or self.cajero, sesion_caja=sesion,
            total=valor, estado=Sale.Estado.COMPLETADA,
        )
        SalePayment.objects.create(venta=venta, metodo_pago=self.metodo(codigo), valor=valor)
        registrar_venta_en_caja(venta)

    def mover(self, sesion, tipo, valor, usuario=None):
        CashMovement.objects.create(sesion=sesion, usuario=usuario or self.cajero, tipo=tipo,
                                    concepto=f'{tipo} de prueba', valor=valor)

    def cerrar(self, sesion, usuario=None):
        cerrar_caja(sesion, arqueo(**{'100000': 1}), usuario=usuario or self.cajero)
        sesion.refresh_from_db()
        return sesion

    def saldo(self):
        return tesoreria.saldo(self.caja_mayor)

    # ---- traslado automático ----
    def test_efectivo_neto_de_varias_cajas_va_a_caja_mayor(self):
        otro = CustomUser.objects.create_user(username='cajero2', password='x', role='cajero',
                                              empresa=self.empresa, email='c2@x.com')
        s1, s2 = self.abrir(), self.abrir(otro)
        self.vender(s1, 'efectivo', 50000)
        self.vender(s2, 'efectivo', 30000, vendedor=otro)
        self.cerrar(s1)
        self.cerrar(s2, otro)
        self.assertEqual(self.saldo(), Decimal('80000'))
        self.assertEqual(M.objects.filter(metodo=self.caja_mayor).count(), 2)

    def test_gastos_y_retiros_en_efectivo_se_descuentan(self):
        s = self.abrir()
        self.vender(s, 'efectivo', 50000)
        self.mover(s, 'gasto', 10000)
        self.mover(s, 'retiro', 5000)
        self.cerrar(s)
        self.assertEqual(self.saldo(), Decimal('35000'))        # 50.000 − 10.000 − 5.000

    def test_tarjeta_y_transferencia_no_cuentan_como_efectivo(self):
        s = self.abrir()
        self.vender(s, 'banco-bancolombia', 30000)
        self.vender(s, 'addi', 12000)
        self.cerrar(s)
        self.assertEqual(self.saldo(), Decimal('0'))
        self.assertEqual(tesoreria.saldo(self.metodo('banco-bancolombia')), Decimal('30000'))
        self.assertFalse(M.objects.filter(metodo=self.caja_mayor).exists())

    def test_si_salio_mas_efectivo_del_que_entro_caja_mayor_lo_descuenta_una_sola_vez(self):
        s = self.abrir()
        self.mover(s, 'gasto', 20000)                            # sin ventas en efectivo
        s = self.cerrar(s)
        self.assertEqual(self.saldo(), Decimal('-20000'))
        mov = M.objects.get(metodo=self.caja_mayor)
        self.assertEqual((mov.tipo, mov.sesion_id, mov.origen), ('egreso', s.pk, 'cierre_caja'))
        s.save()
        tesoreria.acreditar_cierre(s)
        self.assertEqual(M.objects.filter(metodo=self.caja_mayor).count(), 1)
        self.assertEqual(self.saldo(), Decimal('-20000'))

    def test_un_cierre_no_se_acredita_dos_veces(self):
        s = self.abrir()
        self.vender(s, 'efectivo', 50000)
        s = self.cerrar(s)
        s.save()
        tesoreria.acreditar_cierre(s)
        self.assertEqual(tesoreria.sincronizar_cierres(self.empresa), 0)
        self.assertEqual(self.saldo(), Decimal('50000'))
        self.assertEqual(M.objects.filter(metodo=self.caja_mayor).count(), 1)

    # ---- cierres anteriores / pendientes ----
    def cierre_antiguo_sin_acreditar(self):
        s = self.abrir()
        self.vender(s, 'efectivo', 50000)
        self.vender(s, 'banco-bbva', 7000)
        s = self.cerrar(s)
        M.objects.all().delete()            # como si el cierre se hubiera hecho antes de existir el libro
        return s

    def test_sincronizar_traslada_cierres_pendientes_una_vez(self):
        s = self.cierre_antiguo_sin_acreditar()
        self.assertEqual([x.pk for x in tesoreria.cierres_pendientes(self.empresa)], [s.pk])
        self.assertEqual(tesoreria.sincronizar_cierres(self.empresa), 1)
        self.assertEqual(self.saldo(), Decimal('50000'))
        self.assertEqual(tesoreria.saldo(self.metodo('banco-bbva')), Decimal('7000'))
        self.assertEqual(tesoreria.cierres_pendientes(self.empresa), [])
        self.assertEqual(tesoreria.sincronizar_cierres(self.empresa), 0)
        self.assertEqual(self.saldo(), Decimal('50000'))

    def test_pantalla_alerta_boton_y_trazabilidad(self):
        s = self.cierre_antiguo_sin_acreditar()
        self.entrar(self.admin)
        url = reverse('company:metodo_pago_movimientos', args=[self.caja_mayor.pk])
        self.assertContains(self.client.get(url), 'Trasladar cierres pendientes')
        r = self.client.post(reverse('company:metodo_pago_sincronizar_cierres', args=[self.caja_mayor.pk]))
        self.assertEqual(r.status_code, 302)
        self.assertEqual(self.saldo(), Decimal('50000'))
        html = self.client.get(url).content.decode()
        self.assertNotIn('Trasladar cierres pendientes', html)
        self.assertIn(f'Caja {s.numero}', html)                       # enlace a la sesión de origen
        self.assertIn(reverse('cashregister:session_detail', args=[s.pk]), html)
        self.client.post(reverse('company:metodo_pago_sincronizar_cierres', args=[self.caja_mayor.pk]))
        self.assertEqual(self.saldo(), Decimal('50000'))              # repetir no duplica

    def test_sincronizar_solo_admin_y_solo_caja_mayor(self):
        self.cierre_antiguo_sin_acreditar()
        url = reverse('company:metodo_pago_sincronizar_cierres', args=[self.caja_mayor.pk])
        self.entrar(self.cajero)
        self.assertIn(self.client.post(url, HTTP_REFERER='/x/').status_code, (302, 403))   # sin permiso
        self.assertEqual(self.saldo(), Decimal('0'))
        self.entrar(self.admin)
        self.client.post(reverse('company:metodo_pago_sincronizar_cierres', args=[self.metodo('addi').pk]))
        self.assertEqual(self.saldo(), Decimal('0'))                  # en otro método no hace nada

    # ---- multiempresa ----
    def test_cada_empresa_tiene_su_caja_mayor(self):
        s = self.abrir()
        self.vender(s, 'efectivo', 50000)
        self.cerrar(s)
        otra_company = Company.para_empresa(self.otra)
        tesoreria.asegurar_metodos_tesoreria(otra_company)
        otra_cm = otra_company.metodos_pago.get(codigo='caja-mayor')
        self.assertNotEqual(otra_cm.pk, self.caja_mayor.pk)
        self.assertEqual(tesoreria.saldo(otra_cm), Decimal('0'))
        self.cierre_antiguo_sin_acreditar()
        tesoreria.sincronizar_cierres(self.otra)                      # sincronizar la otra empresa no toca la mía
        self.assertEqual(tesoreria.saldo(otra_cm), Decimal('0'))
        self.assertEqual(self.saldo(), Decimal('0'))
        ajeno = self.client
        self.entrar(self.admin)
        r = ajeno.post(reverse('company:metodo_pago_sincronizar_cierres', args=[otra_cm.pk]))
        self.assertEqual(r.status_code, 404)

    def test_gasto_en_efectivo_del_modulo_egresos_reduce_el_neto(self):
        from ingresos_egresos import services as ie
        from platform_admin.models import EmpresaModulo, Modulo
        s = self.abrir()
        self.vender(s, 'efectivo', 50000)
        cat = ie.categorias_de(self.empresa).first()
        ie.registrar_gasto(self.empresa, self.cajero, categoria_id=cat.pk, descripcion='Domicilio',
                           valor='8000', fecha=s.business_date, metodo_id=self.metodo('efectivo').pk)
        self.cerrar(s)
        self.assertEqual(self.saldo(), Decimal('42000'))

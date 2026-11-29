"""
Saldos por método de pago: BANCO BANCOLOMBIA, ADDI, BANCO BBVA, CAJA MAYOR…
Cierre de caja que acredita los saldos, libro de movimientos y su pantalla.
"""

from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from cashregister.denominations import DENOMINACIONES
from cashregister.models import CajaConfigurada, CashSession
from cashregister.services import cerrar_caja, registrar_venta_en_caja
from clients.models import Client
from company import tesoreria
from company.models import Company, MovimientoMetodoPago, PaymentMethod
from platform_admin.models import EmpresaModulo, Modulo
from sales.models import Sale, SalePayment
from tenants.models import Empresa

CustomUser = get_user_model()
M = MovimientoMetodoPago


def arqueo(**valores):
    return {str(d): valores.get(str(d), 0) for d in DENOMINACIONES}


class TesoreriaBase(TestCase):

    def setUp(self):
        self.empresa = Empresa.objects.create(nombre_comercial='Tienda', nit='900111000-1', estado='activa')
        self.otra = Empresa.objects.create(nombre_comercial='Otra', nit='900222000-1', estado='activa')
        modulo, _ = Modulo.objects.get_or_create(codigo='caja', defaults={'nombre': 'Caja'})
        for e in (self.empresa, self.otra):
            EmpresaModulo.objects.update_or_create(empresa=e, modulo=modulo, defaults={'activo': True})
        self.admin = CustomUser.objects.create_user(
            username='admin', password='x', role='admin', empresa=self.empresa, email='a@x.com')
        self.cajero = CustomUser.objects.create_user(
            username='cajero', password='x', role='cajero', empresa=self.empresa, email='c@x.com')
        self.company = Company.para_empresa(self.empresa)
        PaymentMethod.crear_predeterminados(self.company)
        tesoreria.asegurar_metodos_tesoreria(self.company)
        self.metodo = lambda codigo: self.company.metodos_pago.get(codigo=codigo)

    def entrar(self, usuario, empresa=None):
        self.client.force_login(usuario)
        s = self.client.session
        s['empresa_activa_id'] = (empresa or self.empresa).pk
        s.save()


class MetodosYSaldosTests(TesoreriaBase):

    def test_empresa_nueva_sin_catalogo_puede_configurar_sus_metodos(self):
        dueno = CustomUser.objects.create_user(
            username='dueno-otra', role='admin', empresa=self.otra, es_dueno=True,
        )
        self.entrar(dueno, self.otra)
        company = Company.para_empresa(self.otra)
        url = reverse('company:config') + '?tab=metodos_pago'
        self.assertEqual(self.client.get(url).status_code, 200)
        self.assertEqual(tesoreria.cuentas_tesoreria(self.otra), ([], Decimal('0')))
        self.assertEqual(tesoreria.cierres_pendientes(self.otra), [])
        self.assertFalse(company.metodos_pago.exists())

        respuesta = self.client.post(reverse('company:payment_method_create'), {
            'nombre': 'Efectivo local', 'codigo': 'efectivo', 'afecta_caja': 'on', 'activo': 'on',
        })
        self.assertRedirects(respuesta, url)
        metodo = PaymentMethod.activos_de(self.otra).get()
        self.assertEqual(metodo.nombre, 'Efectivo local')
        url_caja = reverse('cashregister:configuracion')
        self.assertContains(self.client.get(url_caja), url)
        respuesta = self.client.post(url_caja, {
            'nombre': 'Caja principal', 'responsable': dueno.pk, 'metodos': [metodo.pk],
            'efectivo_inicial': '0', 'activa': 'on',
        })
        self.assertRedirects(respuesta, url_caja)
        caja = CajaConfigurada.objects.get(empresa=self.otra)
        self.assertEqual(list(caja.metodos.all()), [metodo])
        self.assertContains(self.client.get(url), 'Desactivar todos')
        self.assertRedirects(self.client.post(url, {'seccion': 'desactivar_catalogo_pagos'}), url)
        self.assertFalse(PaymentMethod.activos_de(self.otra).exists())
        self.assertTrue(PaymentMethod.activos_de(self.empresa).exists())
        self.assertEqual(list(caja.metodos.values_list('pk', flat=True)), [metodo.pk])
        self.assertContains(self.client.get(url + '&estado=inactivos'), 'Efectivo local')
        respuesta = self.client.post(reverse('company:payment_method_create'), {
            'nombre': 'Otro efectivo', 'codigo': 'efectivo', 'activo': 'on',
        }, follow=True)
        self.assertContains(respuesta, 'Ese código ya existe.')
        self.assertEqual(company.metodos_pago.count(), 1)

    def test_aparecen_los_metodos_pedidos_y_es_idempotente(self):
        tesoreria.asegurar_metodos_tesoreria(self.company)
        nombres = set(self.company.metodos_pago.values_list('nombre', flat=True))
        for esperado in ('BANCO BANCOLOMBIA', 'ADDI', 'BANCO BBVA', 'CAJA MAYOR', 'Crédito'):
            self.assertIn(esperado, nombres)
        self.assertEqual(self.company.metodos_pago.filter(codigo='caja-mayor').count(), 1)
        # Los 7 métodos de siempre siguen intactos.
        for codigo in ('efectivo', 'tarjeta_debito', 'nequi', 'credito'):
            self.assertTrue(self.company.metodos_pago.filter(codigo=codigo).exists())

    def test_caja_mayor_no_se_ofrece_en_el_pos_pero_los_bancos_si(self):
        codigos = set(PaymentMethod.activos_de(self.empresa).values_list('codigo', flat=True))
        self.assertNotIn('caja-mayor', codigos)
        self.assertIn('banco-bancolombia', codigos)
        self.assertIn('efectivo', codigos)

    def test_registrar_y_saldo(self):
        banco = self.metodo('banco-bancolombia')
        tesoreria.registrar(banco, M.Tipo.INGRESO, 100000, 'Saldo inicial')
        tesoreria.registrar(banco, M.Tipo.EGRESO, 30000, 'Pago')
        self.assertEqual(tesoreria.saldo(banco), Decimal('70000'))

    def test_egreso_mayor_al_saldo_se_rechaza_y_no_registra_nada(self):
        banco = self.metodo('banco-bbva')
        tesoreria.registrar(banco, M.Tipo.INGRESO, 1000, 'Saldo inicial')
        with self.assertRaises(ValueError) as ctx:
            tesoreria.registrar(banco, M.Tipo.EGRESO, 5000, 'Pago')
        self.assertIn('Saldo insuficiente', str(ctx.exception))
        self.assertEqual(tesoreria.saldo(banco), Decimal('1000'))
        self.assertEqual(M.objects.filter(metodo=banco).count(), 1)

    def test_valor_y_concepto_validos(self):
        banco = self.metodo('addi')
        for valor, concepto in ((0, 'x'), (-5, 'x'), (10, '   ')):
            with self.assertRaises(ValueError):
                tesoreria.registrar(banco, M.Tipo.INGRESO, valor, concepto)


class CierreDeCajaTests(TesoreriaBase):

    def abrir(self):
        return CashSession.objects.create(
            empresa=self.empresa, usuario=self.cajero, apertura_denominaciones=arqueo(**{'100000': 1}), saldo_inicial=0,
        )

    def vender(self, sesion, cliente, codigo_metodo, valor):
        venta = Sale.objects.create(
            empresa=self.empresa, cliente=cliente, vendedor=self.cajero, sesion_caja=sesion,
            total=valor, estado=Sale.Estado.COMPLETADA,
        )
        SalePayment.objects.create(venta=venta, metodo_pago=self.metodo(codigo_metodo), valor=valor)
        registrar_venta_en_caja(venta)
        return venta

    def test_cierre_suma_efectivo_a_caja_mayor_y_cada_metodo_a_su_saldo(self):
        sesion = self.abrir()
        self.assertEqual(sesion.saldo_inicial, Decimal('100000'))
        cliente = Client.objects.create(empresa=self.empresa, nombre='Cliente', documento='1')
        self.vender(sesion, cliente, 'efectivo', 50000)
        self.vender(sesion, cliente, 'banco-bancolombia', 30000)
        self.vender(sesion, cliente, 'addi', 12000)
        self.vender(sesion, cliente, 'credito', 20000)

        cerrar_caja(sesion, arqueo(**{'100000': 1, '50000': 1}), usuario=self.cajero)

        # Efectivo neto = saldo final (150.000) − base de apertura (100.000).
        self.assertEqual(tesoreria.saldo(self.metodo('caja-mayor')), Decimal('50000'))
        self.assertEqual(tesoreria.saldo(self.metodo('banco-bancolombia')), Decimal('30000'))
        self.assertEqual(tesoreria.saldo(self.metodo('addi')), Decimal('12000'))
        self.assertEqual(tesoreria.saldo(self.metodo('credito')), Decimal('20000'))
        self.assertEqual(tesoreria.saldo(self.metodo('efectivo')), Decimal('0'))   # el efectivo va a CAJA MAYOR
        self.assertEqual(tesoreria.saldo(self.metodo('banco-bbva')), Decimal('0'))
        mov = M.objects.get(metodo=self.metodo('caja-mayor'))
        self.assertEqual((mov.origen, mov.sesion_id, mov.fecha), ('cierre_caja', sesion.pk, sesion.business_date))

    def test_acreditar_dos_veces_no_duplica(self):
        sesion = self.abrir()
        cliente = Client.objects.create(empresa=self.empresa, nombre='Cliente', documento='1')
        self.vender(sesion, cliente, 'banco-bancolombia', 30000)
        cerrar_caja(sesion, arqueo(**{'100000': 1}), usuario=self.cajero)
        sesion.refresh_from_db()
        antes = M.objects.count()
        tesoreria.acreditar_cierre(sesion)
        sesion.save()   # guardar de nuevo la sesión cerrada tampoco duplica
        self.assertEqual(M.objects.count(), antes)
        self.assertEqual(tesoreria.saldo(self.metodo('banco-bancolombia')), Decimal('30000'))

    def test_cierre_sin_ventas_ni_efectivo_no_crea_movimientos(self):
        sesion = self.abrir()
        cerrar_caja(sesion, arqueo(**{'100000': 1}), usuario=self.cajero)
        self.assertFalse(M.objects.exists())

    def test_cierre_automatico_tambien_acredita(self):
        # El cierre por cambio de día guarda la sesión con estado cerrada
        # (cashregister.daily.expirar_sesiones): la señal cubre ambos cierres.
        sesion = self.abrir()
        cliente = Client.objects.create(empresa=self.empresa, nombre='Cliente', documento='1')
        self.vender(sesion, cliente, 'banco-bbva', 8000)
        sesion.estado = CashSession.Estado.CERRADA
        sesion.saldo_final = sesion.saldo_inicial
        sesion.save()
        self.assertEqual(tesoreria.saldo(self.metodo('banco-bbva')), Decimal('8000'))

    def test_un_error_al_acreditar_nunca_rompe_el_cierre_de_caja(self):
        sesion = self.abrir()
        with patch('company.tesoreria.acreditar_cierre', side_effect=RuntimeError('boom')):
            cerrar_caja(sesion, arqueo(**{'100000': 1}), usuario=self.cajero)
        sesion.refresh_from_db()
        self.assertEqual(sesion.estado, CashSession.Estado.CERRADA)

    def test_los_saldos_son_por_empresa(self):
        sesion = self.abrir()
        cliente = Client.objects.create(empresa=self.empresa, nombre='Cliente', documento='1')
        self.vender(sesion, cliente, 'banco-bancolombia', 30000)
        cerrar_caja(sesion, arqueo(**{'100000': 1}), usuario=self.cajero)
        otra_company = Company.para_empresa(self.otra)
        tesoreria.asegurar_metodos_tesoreria(otra_company)
        self.assertEqual(tesoreria.saldo(otra_company.metodos_pago.get(codigo='banco-bancolombia')), Decimal('0'))


class PantallaMovimientosTests(TesoreriaBase):

    def url(self, nombre, metodo):
        return reverse(nombre, args=[metodo.pk])

    def test_pestana_metodos_muestra_los_nuevos_con_saldo_y_enlace(self):
        banco = self.metodo('banco-bancolombia')
        tesoreria.registrar(banco, M.Tipo.INGRESO, 250000, 'Saldo inicial')
        self.entrar(self.admin)
        resp = self.client.get(reverse('company:config') + '?tab=metodos_pago')
        self.assertContains(resp, 'BANCO BANCOLOMBIA')
        self.assertContains(resp, 'CAJA MAYOR')
        self.assertContains(resp, self.url('company:metodo_pago_movimientos', banco))
        self.assertContains(resp, '250000')

    def test_movimientos_por_fecha_con_saldo_acumulado_y_filtros(self):
        from datetime import date
        banco = self.metodo('banco-bancolombia')
        tesoreria.registrar(banco, M.Tipo.INGRESO, 100000, 'Saldo inicial', fecha=date(2026, 10, 1))
        tesoreria.registrar(banco, M.Tipo.EGRESO, 40000, 'Pago proveedor', fecha=date(2026, 10, 3))
        tesoreria.registrar(banco, M.Tipo.INGRESO, 10000, 'Consignación', fecha=date(2026, 10, 5))
        self.entrar(self.admin)
        resp = self.client.get(self.url('company:metodo_pago_movimientos', banco))
        self.assertEqual(resp.context['saldo_actual'], Decimal('70000'))
        self.assertEqual([f['saldo'] for f in resp.context['filas']], [Decimal('70000'), Decimal('60000'), Decimal('100000')])
        resp = self.client.get(self.url('company:metodo_pago_movimientos', banco) + '?desde=2026-10-03&hasta=2026-10-04')
        self.assertEqual(resp.context['saldo_inicial'], Decimal('100000'))
        self.assertEqual(len(resp.context['filas']), 1)
        self.assertEqual(resp.context['filas'][0]['saldo'], Decimal('60000'))
        self.assertEqual(resp.context['saldo_actual'], Decimal('70000'))   # el actual no depende del filtro

    def test_solo_admin_y_solo_metodos_de_la_empresa_activa(self):
        banco = self.metodo('banco-bancolombia')
        self.entrar(self.cajero)
        self.assertEqual(self.client.get(self.url('company:metodo_pago_movimientos', banco)).status_code, 403)
        otra_company = Company.para_empresa(self.otra)
        tesoreria.asegurar_metodos_tesoreria(otra_company)
        ajeno = otra_company.metodos_pago.get(codigo='banco-bancolombia')
        self.entrar(self.admin)
        self.assertEqual(self.client.get(self.url('company:metodo_pago_movimientos', ajeno)).status_code, 404)
        self.assertEqual(self.client.post(self.url('company:metodo_pago_movimiento_crear', ajeno),
                                          {'tipo': 'ingreso', 'valor': '5', 'concepto': 'x'}).status_code, 404)

    def test_registrar_movimiento_manual(self):
        banco = self.metodo('banco-bbva')
        self.entrar(self.admin)
        self.client.post(self.url('company:metodo_pago_movimiento_crear', banco),
                         {'tipo': 'ingreso', 'valor': '90000', 'concepto': 'Saldo inicial', 'fecha': '2026-10-01'})
        self.assertEqual(tesoreria.saldo(banco), Decimal('90000'))
        mov = M.objects.get()
        self.assertEqual((mov.origen, mov.usuario), ('manual', self.admin))

    def test_egreso_manual_sin_saldo_no_registra(self):
        banco = self.metodo('banco-bbva')
        self.entrar(self.admin)
        self.client.post(self.url('company:metodo_pago_movimiento_crear', banco),
                         {'tipo': 'egreso', 'valor': '1', 'concepto': 'Retiro'})
        self.assertFalse(M.objects.exists())

    def test_crear_movimiento_por_get_no_hace_nada(self):
        self.entrar(self.admin)
        resp = self.client.get(self.url('company:metodo_pago_movimiento_crear', self.metodo('addi')))
        self.assertEqual(resp.status_code, 405)

"""Flujo completo de "Venta a crédito": POS -> cuenta por cobrar -> abonos.

Ejecutar con: python manage.py test creditos

Se prueba a través de las vistas reales (mismas URLs y campos que envía el
POS), no solo con los servicios, para validar la integración con ventas,
clientes, caja y multiempresa.
"""

import datetime
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from cashregister.denominations import DENOMINACIONES
from cashregister.models import CashMovement, CashSession
from clients.models import Client
from company.models import Company, MovimientoMetodoPago, PaymentMethod
from creditos.models import AbonoCredito, Credito
from inventory.models import Category, Product, ProductoEmpresa
from platform_admin.models import EmpresaModulo, Modulo
from sales.models import Sale
from tenants.models import Empresa

User = get_user_model()


def arqueo(**valores):
    return {str(d): valores.get(str(d), 0) for d in DENOMINACIONES}


class BaseCreditos(TestCase):
    modulos = ('ventas', 'clientes', 'caja', 'inventario', 'creditos')

    def setUp(self):
        self.empresa = Empresa.objects.create(nombre_comercial='Tienda Uno', nit='900100100-1', estado='activa')
        self.otra = Empresa.objects.create(nombre_comercial='Tienda Dos', nit='900200200-2', estado='activa')
        for emp in (self.empresa, self.otra):
            for codigo in self.modulos:
                m, _ = Modulo.objects.get_or_create(codigo=codigo, defaults={'nombre': codigo.title()})
                EmpresaModulo.objects.update_or_create(empresa=emp, modulo=m, defaults={'activo': True})

        self.admin = User.objects.create_user(
            username='admin1', password='x', role='admin', empresa=self.empresa, email='a1@x.com')
        self.admin2 = User.objects.create_user(
            username='admin2', password='x', role='admin', empresa=self.otra, email='a2@x.com')

        self.company = Company.para_empresa(self.empresa)
        PaymentMethod.crear_predeterminados(self.company)
        PaymentMethod.crear_predeterminados(Company.para_empresa(self.otra))
        self.efectivo = self.company.metodos_pago.get(codigo='efectivo')
        self.transferencia = self.company.metodos_pago.get(codigo='transferencia')
        self.legacy_credito = self.company.metodos_pago.get(codigo='credito')

        cat = Category.objects.create(empresa=self.empresa, nombre='General')
        self.producto = Product.objects.create(
            empresa=self.empresa, codigo='P1', nombre='Celular', categoria=cat,
            precio_compra=50000, precio_venta=100000)
        ProductoEmpresa.objects.update_or_create(
            producto=self.producto, empresa=self.empresa,
            defaults={'stock': 10, 'precio_venta': 100000, 'precio_compra': 50000})

        self.cliente = Client.objects.create(empresa=self.empresa, nombre='Ana', apellido='Pérez', documento='1010')
        self.mostrador = Client.objects.create(empresa=self.empresa, nombre='Cliente', apellido='Mostrador', documento='CF-000000')

        self.sesion = CashSession.objects.create(
            empresa=self.empresa, usuario=self.admin, saldo_inicial=0,
            apertura_denominaciones=arqueo(**{'100000': 1}))
        self.entrar(self.admin, self.empresa)

    # ---- helpers ----
    def entrar(self, usuario, empresa):
        self.client.force_login(usuario)
        s = self.client.session
        s['empresa_activa_id'] = empresa.pk
        s.save()

    def stock(self):
        return ProductoEmpresa.objects.get(producto=self.producto, empresa=self.empresa).stock

    def vender(self, cliente=None, abonos=(), credito=True, vence='', cantidad=1):
        """POST idéntico al del POS. `abonos` = [(PaymentMethod, valor)]."""
        datos = {
            'origen': 'pos', 'cliente': (cliente or self.cliente).pk, 'descuento_porcentaje': '0',
            'producto_id': [self.producto.pk], 'cantidad': [cantidad], 'precio_unitario': ['100000'],
            'descuento_item': ['0'],
            'pago_metodo': [m.pk for m, _ in abonos], 'pago_valor': [str(v) for _, v in abonos],
        }
        if credito:
            datos['venta_credito'] = '1'
        if vence:
            datos['fecha_vencimiento'] = vence
        return self.client.post(reverse('sales:sale_create'), datos)

    def saldo_cliente(self):
        ce = self.cliente.para_empresa(self.empresa)
        self.cliente.refresh_from_db()
        return ce.saldo_utilizado, self.cliente.saldo_utilizado


class VentaACreditoTests(BaseCreditos):

    def test_credito_con_abono_en_efectivo_crea_cuenta_por_cobrar_y_mueve_caja(self):
        r = self.vender(abonos=[(self.efectivo, 30000)])
        self.assertEqual(r.status_code, 302, getattr(r, 'content', b'')[:500])
        venta = Sale.objects.get()
        credito = Credito.objects.get()
        # Cuenta por cobrar
        self.assertEqual((credito.venta_id, credito.cliente_id, credito.empresa_id), (venta.pk, self.cliente.pk, self.empresa.pk))
        self.assertEqual((credito.valor_total, credito.abono_inicial, credito.saldo_pendiente),
                         (Decimal('100000.00'), Decimal('30000'), Decimal('70000.00')))
        self.assertEqual(credito.estado_deuda, 'parcial')
        # La venta: pagos cuadran con el total (efectivo + saldo financiado)
        self.assertEqual(sum(p.valor for p in venta.pagos.all()), venta.total)
        self.assertEqual(sorted(p.metodo_pago.codigo for p in venta.pagos.all()), ['credito', 'efectivo'])
        self.assertEqual(venta.metodo_pago, Sale.MetodoPago.MIXTO)
        self.assertIsNotNone(venta.invoice_number)
        # Stock descontado una sola vez
        self.assertEqual(self.stock(), 9)
        # Caja: SOLO el abono inicial en efectivo (no el total)
        ingresos = CashMovement.objects.filter(sesion=self.sesion, tipo='ingreso')
        self.assertEqual([m.valor for m in ingresos], [Decimal('30000.00')])
        # Cupo del cliente (por empresa y campo heredado)
        self.assertEqual(self.saldo_cliente(), (Decimal('70000.00'), Decimal('70000.00')))

    def test_aparece_de_inmediato_en_creditos_activos_con_todos_los_datos(self):
        self.vender(abonos=[(self.efectivo, 25000)])
        credito = Credito.objects.get()
        r = self.client.get(reverse('creditos:credito_list'))
        self.assertEqual(r.status_code, 200)
        html = r.content.decode()
        for esperado in ('Ana Pérez', '1010', str(credito.venta.numero_factura), '100000', '25000', '75000', 'Abonado'):
            self.assertIn(esperado, html)
        self.assertEqual(r.context['cantidad_activos'], 1)
        self.assertEqual(r.context['total_por_cobrar'], Decimal('75000.00'))

    def test_credito_sin_abono_queda_pendiente_y_no_mueve_caja(self):
        self.vender()
        credito = Credito.objects.get()
        self.assertEqual(credito.saldo_pendiente, Decimal('100000.00'))
        self.assertEqual(credito.estado_deuda, 'pendiente')
        self.assertEqual(Sale.objects.get().metodo_pago, Sale.MetodoPago.CREDITO)
        self.assertFalse(CashMovement.objects.filter(sesion=self.sesion).exists())

    def test_abono_inicial_por_transferencia_no_mueve_el_efectivo_de_caja(self):
        self.vender(abonos=[(self.transferencia, 40000)])
        self.assertEqual(Credito.objects.get().saldo_pendiente, Decimal('60000.00'))
        self.assertFalse(CashMovement.objects.filter(sesion=self.sesion).exists())

    def test_cliente_mostrador_se_rechaza_y_no_deja_nada_guardado(self):
        r = self.vender(cliente=self.mostrador)
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'cliente real')
        self.assertFalse(Sale.objects.exists())
        self.assertFalse(Credito.objects.exists())
        self.assertEqual(self.stock(), 10)

    def test_abono_que_cubre_todo_el_total_se_rechaza(self):
        r = self.vender(abonos=[(self.efectivo, 100000)])
        self.assertContains(r, 'cubre todo el total')
        self.assertFalse(Sale.objects.exists())
        self.assertEqual(self.stock(), 10)

    def test_cupo_insuficiente_rechaza_y_revierte(self):
        ce = self.cliente.para_empresa(self.empresa)
        ce.limite_credito = Decimal('50000')
        ce.save()
        r = self.vender(abonos=[(self.efectivo, 20000)])     # saldo 80.000 > cupo 50.000
        self.assertContains(r, 'cupo de crédito')
        self.assertFalse(Sale.objects.exists())
        self.assertEqual(self.saldo_cliente(), (Decimal('0'), Decimal('0')))

    def test_cupo_alcanza(self):
        ce = self.cliente.para_empresa(self.empresa)
        ce.limite_credito = Decimal('200000')
        ce.save()
        self.vender(abonos=[(self.efectivo, 20000)])
        self.assertEqual(Credito.objects.count(), 1)

    def test_modulo_creditos_inactivo_no_permite_vender_a_credito(self):
        EmpresaModulo.objects.filter(empresa=self.empresa, modulo__codigo='creditos').update(activo=False)
        r = self.vender()
        self.assertContains(r, 'no está activo')
        self.assertFalse(Sale.objects.exists())

    def test_fecha_de_vencimiento_pasada_se_rechaza(self):
        ayer = (timezone.localdate() - datetime.timedelta(days=1)).isoformat()
        r = self.vender(vence=ayer)
        self.assertContains(r, 'anterior a hoy')
        self.assertFalse(Credito.objects.exists())

    def test_venta_de_contado_no_cambia_y_no_crea_credito(self):
        r = self.vender(abonos=[(self.efectivo, 100000)], credito=False)
        self.assertEqual(r.status_code, 302)
        self.assertEqual(Sale.objects.count(), 1)
        self.assertFalse(Credito.objects.exists())
        self.assertEqual([m.valor for m in CashMovement.objects.filter(sesion=self.sesion)], [Decimal('100000.00')])
        self.assertEqual(self.saldo_cliente(), (Decimal('0'), Decimal('0')))

    def test_metodo_credito_clasico_sigue_funcionando_sin_el_interruptor(self):
        ce = self.cliente.para_empresa(self.empresa)
        self.cliente.limite_credito = Decimal('500000')
        self.cliente.save()
        r = self.vender(abonos=[(self.legacy_credito, 100000)], credito=False)
        self.assertEqual(r.status_code, 302)
        self.assertFalse(Credito.objects.exists())          # comportamiento de siempre
        self.cliente.refresh_from_db()
        self.assertEqual(self.cliente.saldo_utilizado, Decimal('100000.00'))


class AbonosTests(BaseCreditos):

    def setUp(self):
        super().setUp()
        self.vender(abonos=[(self.efectivo, 30000)])           # saldo 70.000
        self.credito = Credito.objects.get()

    def abonar(self, valor, metodo=None, referencia=''):
        return self.client.post(
            reverse('creditos:credito_abonar', args=[self.credito.pk]),
            {'valor': valor, 'metodo_pago': (metodo or self.efectivo).pk, 'observaciones': 'cuota', 'referencia': referencia},
            follow=True)

    def test_abono_en_efectivo_actualiza_saldo_estado_caja_y_cupo(self):
        r = self.abonar(20000)
        self.assertEqual(r.status_code, 200)
        self.credito.refresh_from_db()
        self.assertEqual(self.credito.saldo_pendiente, Decimal('50000.00'))
        self.assertEqual(self.credito.total_abonado, Decimal('50000.00'))
        self.assertEqual(self.credito.estado_deuda, 'parcial')
        abono = AbonoCredito.objects.get()
        self.assertEqual((abono.valor, abono.saldo_posterior, abono.sesion_caja_id), (Decimal('20000.00'), Decimal('50000.00'), self.sesion.pk))
        self.assertEqual(abono.movimiento_caja.valor, Decimal('20000.00'))
        self.assertEqual(abono.movimiento_caja.tipo, 'ingreso')
        self.assertEqual(self.saldo_cliente(), (Decimal('50000.00'), Decimal('50000.00')))

    def test_abonos_hasta_saldar_pasan_a_pagado_y_liberan_cupo(self):
        self.abonar(20000)
        self.abonar(50000)
        self.credito.refresh_from_db()
        self.assertEqual(self.credito.saldo_pendiente, Decimal('0'))
        self.assertEqual(self.credito.estado, Credito.Estado.PAGADO)
        self.assertEqual(self.credito.estado_deuda, 'pagado')
        self.assertEqual(self.saldo_cliente(), (Decimal('0'), Decimal('0')))
        # Ya no admite más abonos
        r = self.abonar(1000)
        self.assertContains(r, 'ya no admite abonos')
        self.assertEqual(AbonoCredito.objects.count(), 2)

    def test_abono_mayor_al_saldo_se_rechaza(self):
        r = self.abonar(70001)
        self.assertContains(r, 'supera el saldo pendiente')
        self.assertFalse(AbonoCredito.objects.exists())
        self.credito.refresh_from_db()
        self.assertEqual(self.credito.saldo_pendiente, Decimal('70000.00'))

    def test_abono_cero_o_negativo_se_rechaza(self):
        for valor in ('0', '-5'):
            self.assertContains(self.abonar(valor), 'mayor a cero')
        self.assertFalse(AbonoCredito.objects.exists())

    def test_mismo_envio_dos_veces_no_duplica_el_abono(self):
        self.abonar(10000, referencia='abc123')
        self.abonar(10000, referencia='abc123')                # doble clic / F5
        self.assertEqual(AbonoCredito.objects.count(), 1)
        self.assertEqual(CashMovement.objects.filter(concepto__startswith='Abono crédito').count(), 1)
        self.credito.refresh_from_db()
        self.assertEqual(self.credito.saldo_pendiente, Decimal('60000.00'))

    def test_abono_en_efectivo_exige_caja_abierta(self):
        self.sesion.estado = 'cerrada'
        self.sesion.save(update_fields=['estado'])
        r = self.abonar(10000)
        self.assertContains(r, 'abrir tu caja')
        self.assertFalse(AbonoCredito.objects.exists())

    def test_abono_por_transferencia_no_toca_la_caja_y_acredita_el_metodo(self):
        antes = CashMovement.objects.filter(sesion=self.sesion).count()
        self.abonar(15000, metodo=self.transferencia)
        self.assertEqual(CashMovement.objects.filter(sesion=self.sesion).count(), antes)
        self.assertIsNone(AbonoCredito.objects.get().movimiento_caja)
        self.assertEqual(
            MovimientoMetodoPago.objects.filter(metodo=self.transferencia, tipo='ingreso').count(), 1)

    def test_metodo_de_otra_empresa_no_sirve(self):
        ajeno = Company.para_empresa(self.otra).metodos_pago.get(codigo='transferencia')
        r = self.abonar(1000, metodo=ajeno)
        self.assertContains(r, 'método de pago válido')
        self.assertFalse(AbonoCredito.objects.exists())

    def test_estado_vencido(self):
        Credito.objects.filter(pk=self.credito.pk).update(
            fecha_vencimiento=timezone.localdate() - datetime.timedelta(days=3))
        self.credito.refresh_from_db()
        self.assertEqual(self.credito.estado_deuda, 'vencido')
        r = self.client.get(reverse('creditos:credito_list') + '?estado=vencido')
        self.assertEqual(len(r.context['creditos']), 1)
        self.assertEqual(r.context['cantidad_vencidos'], 1)
        # un vencido que se salda deja de estar vencido
        self.abonar(70000)
        self.credito.refresh_from_db()
        self.assertEqual(self.credito.estado_deuda, 'pagado')

    def test_filtros_del_listado(self):
        url = reverse('creditos:credito_list')
        self.assertEqual(len(self.client.get(url + '?estado=parcial').context['creditos']), 1)
        self.assertEqual(len(self.client.get(url + '?estado=pendiente').context['creditos']), 0)
        self.assertEqual(len(self.client.get(url + '?estado=pagado').context['creditos']), 0)
        self.assertEqual(len(self.client.get(url + '?q=Ana').context['creditos']), 1)
        self.assertEqual(len(self.client.get(url + '?q=zzz').context['creditos']), 0)
        self.assertEqual(len(self.client.get(url + '?q=%d' % self.credito.venta.invoice_number).context['creditos']), 1)

    def test_detalle_muestra_historial_y_saldo(self):
        self.abonar(20000)
        r = self.client.get(reverse('creditos:credito_detail', args=[self.credito.pk]))
        self.assertEqual(r.status_code, 200)
        html = r.content.decode()
        self.assertIn('Abono inicial', html)
        self.assertIn('saldo $ 50000', html)   # saldo tras el abono


class MultiempresaYAnulacionTests(BaseCreditos):

    def setUp(self):
        super().setUp()
        self.vender(abonos=[(self.efectivo, 30000)])
        self.credito = Credito.objects.get()

    def test_otra_empresa_no_ve_ni_abona_el_credito(self):
        self.entrar(self.admin2, self.otra)
        self.assertEqual(len(self.client.get(reverse('creditos:credito_list')).context['creditos']), 0)
        self.assertEqual(self.client.get(reverse('creditos:credito_detail', args=[self.credito.pk])).status_code, 404)
        r = self.client.post(reverse('creditos:credito_abonar', args=[self.credito.pk]),
                             {'valor': 1000, 'metodo_pago': 1})
        self.assertEqual(r.status_code, 404)
        self.credito.refresh_from_db()
        self.assertEqual(self.credito.saldo_pendiente, Decimal('70000.00'))

    def test_una_venta_nunca_genera_dos_cuentas_por_cobrar(self):
        from creditos.services import registrar_venta_financiada
        from django.http import QueryDict
        venta = Sale.objects.get()
        with self.assertRaisesMessage(ValueError, 'ya tiene una cuenta por cobrar'):
            registrar_venta_financiada(venta, self.empresa, self.admin, QueryDict(''))
        self.assertEqual(Credito.objects.count(), 1)

    def test_anular_venta_a_credito_sin_abonos_devuelve_stock_cupo_y_caja(self):
        venta = Sale.objects.get()
        url_anular = reverse('sales:sale_void', args=[venta.pk])
        detalle = self.client.get(reverse('creditos:credito_detail', args=[self.credito.pk]))
        self.assertContains(detalle, url_anular)
        self.assertContains(detalle, 'Anular venta y crédito')
        r = self.client.post(url_anular, {'motivo': 'Anulación de prueba', 'confirmar': 'on'})
        self.assertEqual(r.status_code, 302)
        venta.refresh_from_db()
        self.credito.refresh_from_db()
        self.assertEqual(venta.estado, Sale.Estado.ANULADA)
        self.assertEqual(self.credito.estado, Credito.Estado.ANULADO)
        self.assertEqual(self.credito.estado_deuda, 'anulado')
        self.assertEqual(self.stock(), 10)
        self.assertEqual(self.saldo_cliente(), (Decimal('0'), Decimal('0')))      # sin doble reverso
        tipos = sorted(m.tipo for m in CashMovement.objects.filter(sesion=self.sesion))
        self.assertEqual(tipos, ['ajuste_negativo', 'ingreso'])                    # abono inicial compensado
        # ya no cuenta como por cobrar
        self.assertEqual(self.client.get(reverse('creditos:credito_list')).context['total_por_cobrar'], Decimal('0'))

    def test_no_se_puede_anular_si_ya_hay_abonos_posteriores(self):
        self.client.post(reverse('creditos:credito_abonar', args=[self.credito.pk]),
                         {'valor': 10000, 'metodo_pago': self.efectivo.pk})
        venta = Sale.objects.get()
        r = self.client.post(reverse('sales:sale_void', args=[venta.pk]), {'motivo': 'Anulación de prueba', 'confirmar': 'on'}, follow=True)
        self.assertContains(r, 'abonos posteriores')
        venta.refresh_from_db()
        self.assertEqual(venta.estado, Sale.Estado.COMPLETADA)
        self.assertEqual(self.stock(), 9)

    def test_cajero_sin_rol_no_entra(self):
        cajero = User.objects.create_user(username='caj', password='x', role='cajero', empresa=self.empresa, email='c@x.com')
        self.entrar(cajero, self.empresa)
        self.assertIn(self.client.get(reverse('creditos:credito_list')).status_code, (302, 403))

    def test_modulo_inactivo_bloquea_las_pantallas(self):
        EmpresaModulo.objects.filter(empresa=self.empresa, modulo__codigo='creditos').update(activo=False)
        self.assertIn(self.client.get(reverse('creditos:credito_list')).status_code, (302, 403))


class InterfazPOSTests(BaseCreditos):

    def test_superadmin_puede_asignar_y_retirar_creditos_por_empresa(self):
        EmpresaModulo.objects.filter(modulo__codigo='creditos').delete()
        Modulo.objects.filter(codigo='creditos').delete()
        url_modulos = reverse('platform_admin:empresa_modulos', args=[self.empresa.pk])
        url_pos = reverse('sales:sale_create')
        url_creditos = reverse('creditos:credito_list')
        self.assertNotContains(self.client.get(url_pos), f'href="{url_creditos}"')
        self.assertIn(self.client.get(url_modulos).status_code, (302, 403))

        superadmin = User.objects.create_superuser(username='super-admin', password='x', email='root@example.com')
        self.client.force_login(superadmin)
        self.assertContains(self.client.get(url_modulos), 'Créditos')
        modulo = Modulo.objects.get(codigo='creditos')
        self.assertFalse(EmpresaModulo.objects.filter(modulo=modulo, activo=True).exists())
        ids = list(EmpresaModulo.objects.filter(empresa=self.empresa, activo=True).values_list('modulo_id', flat=True))
        self.assertEqual(self.client.post(url_modulos, {'modulos': [*ids, modulo.pk]}).status_code, 302)
        self.assertFalse(EmpresaModulo.objects.filter(empresa=self.otra, modulo=modulo, activo=True).exists())

        self.entrar(self.admin, self.empresa)
        self.assertContains(self.client.get(url_pos), f'href="{url_creditos}"')
        self.assertEqual(self.client.get(url_creditos).status_code, 200)

        self.client.force_login(superadmin)
        self.assertEqual(self.client.post(url_modulos, {'modulos': ids}).status_code, 302)
        self.entrar(self.admin, self.empresa)
        self.assertNotContains(self.client.get(url_pos), f'href="{url_creditos}"')
        self.assertIn(self.client.get(url_creditos).status_code, (302, 403))

    def test_el_pos_ofrece_el_interruptor_solo_con_el_modulo_activo(self):
        r = self.client.get(reverse('sales:sale_create'))
        self.assertContains(r, 'ventaCreditoSwitch')
        self.assertContains(r, 'Venta a crédito')
        EmpresaModulo.objects.filter(empresa=self.empresa, modulo__codigo='creditos').update(activo=False)
        r = self.client.get(reverse('sales:sale_create'))
        self.assertNotContains(r, 'ventaCreditoSwitch')

    def test_menu_enlaza_a_creditos_activos(self):
        r = self.client.get(reverse('sales:sale_create'))
        self.assertContains(r, reverse('creditos:credito_list'))

    def test_detalle_de_venta_muestra_el_saldo_a_credito(self):
        self.vender(abonos=[(self.efectivo, 30000)])
        venta = Sale.objects.get()
        r = self.client.get(reverse('sales:sale_detail', args=[venta.pk]))
        self.assertContains(r, 'Venta a crédito')
        self.assertContains(r, '70000')

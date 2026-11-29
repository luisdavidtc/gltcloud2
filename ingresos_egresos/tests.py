"""Pruebas de servicios de Ingresos y Egresos. Ejecutar: python manage.py test ingresos_egresos"""
import datetime
from decimal import Decimal as D

from django.test import TestCase

from accounts.models import CustomUser
from cashregister.denominations import DENOMINACIONES
from cashregister.models import CashMovement, CashSession
from cashregister import services as caja
from clients.models import Client
from company import tesoreria
from company.models import Company, MovimientoMetodoPago
from creditos.models import AbonoCredito, Credito
from platform_admin.models import EmpresaModulo, Modulo
from providers.models import Proveedor
from sales.models import Sale
from tenants.models import Empresa

from . import services as s
from .models import Estado, Gasto, IngresoCliente, MovimientoSaldoFavor


class BaseIE(TestCase):
    def setUp(self):
        self.empresa = Empresa.objects.create(nombre_comercial='Tienda', nit='900', estado='activa')
        self.otra = Empresa.objects.create(nombre_comercial='Otra', nit='901', estado='activa')
        self.user = CustomUser.objects.create_user(username='caj', password='x', empresa=self.empresa, role='cajero')
        for cod in ('caja', 'creditos'):
            m, _ = Modulo.objects.get_or_create(codigo=cod, defaults={'nombre': cod})
            EmpresaModulo.objects.update_or_create(empresa=self.empresa, modulo=m, defaults={'activo': True})
        self.sesion = CashSession.objects.create(
            empresa=self.empresa, usuario=self.user, saldo_inicial=0,
            apertura_denominaciones={str(d): 0 for d in DENOMINACIONES},
        )
        self.cliente = Client.objects.create(empresa=self.empresa, nombre='Ana', documento='111')
        self.company = Company.para_empresa(self.empresa)
        tesoreria.asegurar_metodos_tesoreria(self.company)
        self.efectivo = self.company.metodos_pago.create(nombre='Efectivo', codigo='efectivo', afecta_caja=True)
        self.banco = self.company.metodos_pago.get(codigo='banco-bancolombia')
        self.hoy = caja.fecha_operacion(self.empresa)

    def saldo_caja(self):
        return caja.calcular_resumen_movimientos(self.sesion)[0]['saldo_actual']

    def credito(self, total='100000'):
        venta = Sale.objects.create(empresa=self.empresa, cliente=self.cliente, vendedor=self.user,
                                    sesion_caja=self.sesion, total=D(total))
        ce = self.cliente.para_empresa(self.empresa)
        ce.saldo_utilizado = D(total)
        ce.save()
        return Credito.objects.create(empresa=self.empresa, venta=venta, cliente=self.cliente, tipo='credito',
                                      valor_total=D(total), saldo_pendiente=D(total), creado_por=self.user)

    def ingreso(self, **kw):
        datos = dict(cliente_id=self.cliente.pk, metodo_id=self.efectivo.pk, valor='50000', fecha=self.hoy,
                     concepto='Pago cliente', destino='saldo')
        datos.update(kw)
        return s.registrar_ingreso(self.empresa, self.user, **datos)


class IngresosTests(BaseIE):
    def test_saldo_a_favor_efectivo_va_a_caja_una_vez(self):
        ing, creado = self.ingreso()
        self.assertTrue(creado)
        self.assertEqual(ing.numero, f'ING-{ing.pk:06d}')
        self.assertEqual(self.saldo_caja(), D('50000'))
        self.assertEqual(CashMovement.objects.filter(sesion=self.sesion).count(), 1)
        self.assertEqual(s.saldo_favor(self.empresa, self.cliente), D('50000'))
        self.assertEqual(ing.movimiento_caja.tipo, 'ingreso')
        self.assertIsNone(ing.movimiento_metodo)

    def test_metodo_no_efectivo_va_al_libro_del_metodo_no_a_caja(self):
        ing, _ = self.ingreso(metodo_id=self.banco.pk)
        self.assertEqual(self.saldo_caja(), 0)
        self.assertEqual(tesoreria.saldo(self.banco), D('50000'))
        self.assertIsNotNone(ing.movimiento_metodo)

    def test_idempotente_por_referencia(self):
        a, c1 = self.ingreso(referencia='abc')
        b, c2 = self.ingreso(referencia='abc')
        self.assertTrue(c1)
        self.assertFalse(c2)
        self.assertEqual(a.pk, b.pk)
        self.assertEqual(self.saldo_caja(), D('50000'))
        self.assertEqual(s.saldo_favor(self.empresa, self.cliente), D('50000'))

    def test_aplicar_a_deuda_no_duplica_dinero_y_actualiza_credito_y_cupo(self):
        cr = self.credito('100000')
        ing, _ = self.ingreso(valor='40000', destino='deuda')
        cr.refresh_from_db()
        self.assertEqual(cr.saldo_pendiente, D('60000'))
        self.assertEqual(self.saldo_caja(), D('40000'))           # una sola entrada de dinero
        self.assertEqual(CashMovement.objects.count(), 1)
        self.assertEqual(self.cliente.para_empresa(self.empresa).saldo_utilizado, D('60000'))
        self.assertEqual(s.saldo_favor(self.empresa, self.cliente), 0)
        ab = AbonoCredito.objects.get(credito=cr)
        self.assertIsNone(ab.movimiento_caja)
        self.assertEqual((ing.valor_aplicado, ing.valor_saldo_favor), (D('40000'), D('0')))

    def test_excedente_requiere_confirmacion_y_va_a_saldo_favor(self):
        cr = self.credito('30000')
        with self.assertRaises(ValueError):
            self.ingreso(valor='50000', destino='deuda')
        self.assertEqual(IngresoCliente.objects.count(), 0)
        self.assertEqual(self.saldo_caja(), 0)
        ing, _ = self.ingreso(valor='50000', destino='deuda', excedente_a_saldo=True)
        cr.refresh_from_db()
        self.assertEqual(cr.estado, 'pagado')
        self.assertEqual(s.saldo_favor(self.empresa, self.cliente), D('20000'))
        self.assertEqual((ing.valor_aplicado, ing.valor_saldo_favor), (D('30000'), D('20000')))

    def test_validaciones(self):
        for kw in ({'valor': '0'}, {'valor': '-5'}, {'valor': 'abc'}, {'concepto': ' '},
                   {'fecha': self.hoy + datetime.timedelta(days=1)}, {'metodo_id': 99999}, {'cliente_id': 99999}):
            with self.assertRaises(ValueError, msg=str(kw)):
                self.ingreso(**kw)
        with self.assertRaises(ValueError):          # sin deudas
            self.ingreso(destino='deuda')
        self.assertEqual(IngresoCliente.objects.count(), 0)
        self.assertEqual(CashMovement.objects.count(), 0)

    def test_efectivo_exige_caja_abierta(self):
        self.sesion.estado = 'cerrada'
        self.sesion.save()
        with self.assertRaises(ValueError):
            self.ingreso()
        self.assertEqual(IngresoCliente.objects.count(), 0)

    def test_anular_revierte_todo_y_no_borra(self):
        cr = self.credito('100000')
        ing, _ = self.ingreso(valor='130000', destino='deuda', excedente_a_saldo=True)
        self.assertEqual(self.saldo_caja(), D('130000'))
        s.anular_ingreso(self.empresa, self.user, ing.pk, 'Error de digitación')
        ing.refresh_from_db(); cr.refresh_from_db()
        self.assertEqual(ing.estado, Estado.ANULADO)
        self.assertEqual(cr.saldo_pendiente, D('100000'))
        self.assertEqual(cr.estado, 'activo')
        self.assertEqual(self.cliente.para_empresa(self.empresa).saldo_utilizado, D('100000'))
        self.assertEqual(s.saldo_favor(self.empresa, self.cliente), 0)
        self.assertEqual(self.saldo_caja(), 0)
        self.assertEqual(CashMovement.objects.count(), 2)          # original + ajuste (nada se borra)
        self.assertEqual(ing.anulado_por, self.user)
        with self.assertRaises(ValueError):
            s.anular_ingreso(self.empresa, self.user, ing.pk, 'Otra vez')
        self.assertEqual(self.saldo_caja(), 0)

    def test_no_anula_si_el_saldo_a_favor_ya_se_uso(self):
        ing, _ = self.ingreso(valor='50000')
        cr = self.credito('100000')
        s.usar_saldo_favor(self.empresa, self.user, cliente_id=self.cliente.pk, credito_id=cr.pk, valor='30000')
        with self.assertRaises(ValueError):
            s.anular_ingreso(self.empresa, self.user, ing.pk, 'Quiero anular')
        ing.refresh_from_db()
        self.assertEqual(ing.estado, Estado.CONFIRMADO)
        self.assertEqual(self.saldo_caja(), D('50000'))

    def test_anular_no_efectivo_contraasiento_en_libro(self):
        ing, _ = self.ingreso(metodo_id=self.banco.pk)
        s.anular_ingreso(self.empresa, self.user, ing.pk, 'Consignación rechazada')
        self.assertEqual(tesoreria.saldo(self.banco), 0)
        self.assertEqual(MovimientoMetodoPago.objects.filter(metodo=self.banco).count(), 2)

    def test_usar_saldo_favor_y_revertir(self):
        self.ingreso(valor='50000')
        cr = self.credito('100000')
        mov = s.usar_saldo_favor(self.empresa, self.user, cliente_id=self.cliente.pk, credito_id=cr.pk,
                                 valor='30000', referencia='r1')
        again = s.usar_saldo_favor(self.empresa, self.user, cliente_id=self.cliente.pk, credito_id=cr.pk,
                                   valor='30000', referencia='r1')
        self.assertEqual(mov.pk, again.pk)
        cr.refresh_from_db()
        self.assertEqual(cr.saldo_pendiente, D('70000'))
        self.assertEqual(s.saldo_favor(self.empresa, self.cliente), D('20000'))
        self.assertEqual(self.saldo_caja(), D('50000'))              # no mueve caja
        with self.assertRaises(ValueError):                           # más que su saldo
            s.usar_saldo_favor(self.empresa, self.user, cliente_id=self.cliente.pk, credito_id=cr.pk, valor='25000')
        s.revertir_uso_saldo_favor(self.empresa, self.user, mov.pk, 'Aplicado a deuda equivocada')
        cr.refresh_from_db()
        self.assertEqual(cr.saldo_pendiente, D('100000'))
        self.assertEqual(s.saldo_favor(self.empresa, self.cliente), D('50000'))
        with self.assertRaises(ValueError):
            s.revertir_uso_saldo_favor(self.empresa, self.user, mov.pk, 'Otra vez')

    def test_estado_de_cuenta(self):
        self.credito('100000')
        self.ingreso(valor='150000', destino='deuda', excedente_a_saldo=True)
        ec = s.estado_cuenta(self.empresa, self.cliente)
        self.assertEqual((ec['deuda'], ec['saldo_favor'], ec['neto']), (D('0'), D('50000'), D('-50000')))
        self.assertEqual(len(ec['linea']), 2)

    def test_aislamiento_entre_empresas(self):
        cliente_ajeno = Client.objects.create(empresa=self.otra, nombre='Ajeno', documento='222')
        with self.assertRaises(ValueError):
            self.ingreso(cliente_id=cliente_ajeno.pk)


class GastosTests(BaseIE):
    def setUp(self):
        super().setUp()
        self.cat = s.categorias_de(self.empresa).first()

    def gasto(self, **kw):
        datos = dict(categoria_id=self.cat.pk, descripcion='Pago de arriendo', valor='20000',
                     fecha=self.hoy, metodo_id=self.efectivo.pk)
        datos.update(kw)
        return s.registrar_gasto(self.empresa, self.user, **datos)

    def test_gasto_efectivo_descuenta_caja_como_gasto(self):
        s.registrar_ingreso(self.empresa, self.user, cliente_id=self.cliente.pk, metodo_id=self.efectivo.pk,
                            valor='100000', fecha=self.hoy, concepto='Pago', destino='saldo')
        g, creado = self.gasto()
        self.assertTrue(creado)
        self.assertEqual(g.movimiento_caja.tipo, 'gasto')
        self.assertEqual(self.saldo_caja(), D('80000'))
        self.assertEqual(g.numero, f'GAS-{g.pk:06d}')

    def test_texto_en_mayusculas_y_centavos_en_ingreso_y_gasto(self):
        ingreso, _ = self.ingreso(valor='1250,75', concepto='Anticipo de reparación', observaciones='Pago parcial')
        gasto, _ = self.gasto(valor='250.25', descripcion='Compra de papelería', observaciones='Recibo físico')
        ingreso.refresh_from_db()
        gasto.refresh_from_db()
        self.assertEqual((ingreso.concepto, ingreso.observaciones, ingreso.valor),
                         ('ANTICIPO DE REPARACIÓN', 'PAGO PARCIAL', D('1250.75')))
        self.assertEqual((gasto.descripcion, gasto.observaciones, gasto.valor),
                         ('COMPRA DE PAPELERÍA', 'RECIBO FÍSICO', D('250.25')))
        self.assertEqual(self.saldo_caja(), D('1000.50'))

    def test_efectivo_insuficiente(self):
        with self.assertRaises(ValueError):
            self.gasto(valor='1000')
        self.assertEqual(Gasto.objects.count(), 0)

    def test_gasto_por_banco_valida_saldo_y_va_al_libro(self):
        with self.assertRaises(ValueError):
            self.gasto(metodo_id=self.banco.pk)
        tesoreria.registrar(self.banco, 'ingreso', 100000, 'Saldo inicial', usuario=self.user)
        g, _ = self.gasto(metodo_id=self.banco.pk, fecha=self.hoy - datetime.timedelta(days=2))
        self.assertEqual(tesoreria.saldo(self.banco), D('80000'))
        self.assertEqual(CashMovement.objects.count(), 0)
        self.assertEqual(g.movimiento_metodo.tipo, 'egreso')

    def test_caja_mayor_en_egresos_solo_para_admin(self):
        cuenta = self.company.metodos_pago.get(codigo=tesoreria.CODIGO_CAJA_MAYOR)
        tesoreria.registrar(cuenta, 'ingreso', 100000, 'Saldo inicial', usuario=self.user)
        self.assertNotIn(cuenta, s.metodos_para_gasto(self.empresa, self.user))
        with self.assertRaisesMessage(ValueError, 'Selecciona un método de pago válido'):
            self.gasto(metodo_id=cuenta.pk)
        self.assertFalse(Gasto.objects.exists())

        self.user.role = CustomUser.Roles.ADMIN
        self.user.save(update_fields=['role'])
        self.assertIn(cuenta, s.metodos_para_gasto(self.empresa, self.user))
        self.assertNotIn(cuenta, s.metodos_disponibles(self.empresa))
        gasto, creado = self.gasto(metodo_id=cuenta.pk)
        self.assertTrue(creado)
        self.assertIsNone(gasto.movimiento_caja)
        self.assertEqual(gasto.movimiento_metodo.metodo, cuenta)
        self.assertEqual(tesoreria.saldo(cuenta), D('80000'))

    def test_idempotencia_proveedor_y_categoria_nueva(self):
        prov = Proveedor.objects.create(empresa=self.empresa, razon_social='Surtidora SAS', nit='800')
        tesoreria.registrar(self.banco, 'ingreso', 100000, 'Saldo inicial', usuario=self.user)
        a, c1 = self.gasto(metodo_id=self.banco.pk, referencia='g1', proveedor_id=prov.pk,
                           categoria_id=None, nueva_categoria='Dotación')
        b, c2 = self.gasto(metodo_id=self.banco.pk, referencia='g1')
        self.assertEqual((a.pk, c1, c2), (b.pk, True, False))
        self.assertEqual(tesoreria.saldo(self.banco), D('80000'))
        self.assertEqual(a.categoria.nombre, 'Dotación')
        self.assertEqual(a.proveedor, prov)
        with self.assertRaises(ValueError):
            s.registrar_gasto(self.empresa, self.user, categoria_id=self.cat.pk, descripcion='x' * 5, valor='1',
                              fecha=self.hoy, metodo_id=self.banco.pk, proveedor_id=99999)

    def test_anular_gasto_efectivo_y_corregir(self):
        s.registrar_ingreso(self.empresa, self.user, cliente_id=self.cliente.pk, metodo_id=self.efectivo.pk,
                            valor='100000', fecha=self.hoy, concepto='Pago', destino='saldo')
        g, _ = self.gasto()
        s.anular_gasto(self.empresa, self.user, g.pk, 'Valor equivocado')
        g.refresh_from_db()
        self.assertEqual(g.estado, Estado.ANULADO)
        self.assertEqual(self.saldo_caja(), D('100000'))
        self.assertEqual(g.reverso_caja.tipo, 'ajuste_positivo')
        with self.assertRaises(ValueError):
            s.anular_gasto(self.empresa, self.user, g.pk, 'Otra vez')
        nuevo, _ = self.gasto(valor='25000', corrige_id=g.pk)
        self.assertEqual(nuevo.corrige, g)
        with self.assertRaises(ValueError):                      # ya corregido
            self.gasto(valor='1000', corrige_id=g.pk)

    def test_anular_gasto_banco_devuelve_al_libro(self):
        tesoreria.registrar(self.banco, 'ingreso', 100000, 'Saldo inicial', usuario=self.user)
        g, _ = self.gasto(metodo_id=self.banco.pk)
        s.anular_gasto(self.empresa, self.user, g.pk, 'Duplicado por error')
        self.assertEqual(tesoreria.saldo(self.banco), D('100000'))


# ------------------------------------------------------------------- vistas (HTTP)
import shutil
import tempfile

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.urls import reverse

MEDIA_TMP = tempfile.mkdtemp()


@override_settings(MEDIA_ROOT=MEDIA_TMP)
class VistasTests(BaseIE):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(MEDIA_TMP, ignore_errors=True)

    def setUp(self):
        super().setUp()
        for cod in ('ingresos', 'egresos'):
            m, _ = Modulo.objects.get_or_create(codigo=cod, defaults={'nombre': cod})
            EmpresaModulo.objects.update_or_create(empresa=self.empresa, modulo=m, defaults={'activo': True})
        self.admin = CustomUser.objects.create_user(username='adm', password='x', empresa=self.empresa, role='admin')
        CashSession.objects.create(empresa=self.empresa, usuario=self.admin, saldo_inicial=0,
                                   apertura_denominaciones={str(d): 0 for d in DENOMINACIONES})
        self.tecnico = CustomUser.objects.create_user(username='tec', password='x', empresa=self.empresa, role='tecnico')

    def entrar(self, usuario):
        self.client.force_login(usuario)
        ses = self.client.session
        ses['empresa_activa_id'] = self.empresa.pk
        ses.save()

    def post_ingreso(self, **kw):
        datos = {'cliente': self.cliente.pk, 'metodo_pago': self.efectivo.pk, 'valor': '50000',
                 'fecha': self.hoy.isoformat(), 'concepto': 'Pago', 'destino': 'saldo', 'referencia': 'ref-1'}
        datos.update(kw)
        return self.client.post(reverse('ingresos_egresos:ingreso_create'), datos)

    def test_pantallas_cargan_y_menu(self):
        self.entrar(self.user)
        for nombre in ('ingreso_list', 'ingreso_create', 'estado_cuenta_index', 'gasto_list', 'gasto_create'):
            r = self.client.get(reverse(f'ingresos_egresos:{nombre}'))
            self.assertEqual(r.status_code, 200, nombre)
        self.assertContains(self.client.get(reverse('ingresos_egresos:ingreso_list')), 'Registrar ingreso')

    def test_doble_envio_no_duplica(self):
        self.entrar(self.user)
        r1 = self.post_ingreso()
        r2 = self.post_ingreso()
        self.assertEqual(r1.status_code, 302)
        self.assertEqual(r2.status_code, 302)
        self.assertEqual(IngresoCliente.objects.count(), 1)
        self.assertEqual(self.saldo_caja(), D('50000'))

    def test_flujo_completo_ingreso_estado_cuenta_y_anulacion(self):
        cr = self.credito('100000')
        self.entrar(self.user)
        self.post_ingreso(destino='deuda', valor='120000', excedente_a_saldo='1', metodo_pago=self.banco.pk)
        ing = IngresoCliente.objects.get()
        self.assertEqual((ing.valor_aplicado, ing.valor_saldo_favor), (D('100000'), D('20000')))
        info = self.client.get(reverse('ingresos_egresos:cliente_info', args=[self.cliente.pk])).json()
        self.assertEqual((info['deuda'], info['saldo_favor']), ('0', '20000.00'))
        self.assertContains(self.client.get(reverse('ingresos_egresos:estado_cuenta', args=[self.cliente.pk])), 'ING-')
        self.assertContains(self.client.get(reverse('ingresos_egresos:ingreso_detail', args=[ing.pk])), 'Trazabilidad')
        # el cajero no puede anular (privilegio ingresos.anular solo admin por defecto)
        self.client.post(reverse('ingresos_egresos:ingreso_anular', args=[ing.pk]), {'motivo': 'Error de digitación'},
                         HTTP_REFERER='/x/')
        ing.refresh_from_db()
        self.assertEqual(ing.estado, 'confirmado')
        # el admin sí (y ve la aplicación como abono en el crédito)
        self.entrar(self.admin)
        self.assertContains(self.client.get(reverse('creditos:credito_detail', args=[cr.pk])), 'Aplicación del ingreso')
        self.client.post(reverse('ingresos_egresos:ingreso_anular', args=[ing.pk]), {'motivo': 'Error de digitación'})
        ing.refresh_from_db(); cr.refresh_from_db()
        self.assertEqual(ing.estado, 'anulado')
        self.assertEqual(cr.saldo_pendiente, D('100000'))
        self.assertEqual(tesoreria.saldo(self.banco), 0)
        # no existe vista de borrado
        self.assertEqual(self.client.post(f'/movimientos/ingresos/{ing.pk}/eliminar/').status_code, 404)

    def test_permisos_y_aislamiento(self):
        self.entrar(self.tecnico)
        for nombre in ('ingreso_list', 'gasto_create'):
            r = self.client.get(reverse(f'ingresos_egresos:{nombre}'), HTTP_REFERER='/x/')
            self.assertEqual(r.status_code, 302, nombre)
        ing, _ = self.ingreso()
        otra_user = CustomUser.objects.create_user(username='otro', password='x', empresa=self.otra, role='admin')
        self.client.force_login(otra_user)
        ses = self.client.session; ses['empresa_activa_id'] = self.otra.pk; ses.save()
        self.assertIn(self.client.get(reverse('ingresos_egresos:ingreso_detail', args=[ing.pk])).status_code, (403, 404))

    def test_gasto_con_comprobante_y_validaciones(self):
        self.entrar(self.user)
        self.post_ingreso(valor='100000')
        cat = s.categorias_de(self.empresa).first()
        datos = {'categoria': cat.pk, 'descripcion': 'Transporte', 'valor': '15000', 'fecha': self.hoy.isoformat(),
                 'metodo_pago': self.efectivo.pk, 'referencia': 'g-1'}
        malo = self.client.post(reverse('ingresos_egresos:gasto_create'),
                                {**datos, 'comprobante': SimpleUploadedFile('virus.exe', b'x')})
        self.assertEqual(malo.status_code, 200)
        self.assertEqual(Gasto.objects.count(), 0)
        ok = self.client.post(reverse('ingresos_egresos:gasto_create'),
                              {**datos, 'comprobante': SimpleUploadedFile('rec.pdf', b'%PDF-1.4')})
        self.assertEqual(ok.status_code, 302)
        g = Gasto.objects.get()
        self.assertTrue(g.comprobante.name.endswith('rec.pdf'))
        self.client.post(reverse('ingresos_egresos:gasto_create'), datos)      # reenvío
        self.assertEqual(Gasto.objects.count(), 1)
        self.assertEqual(self.saldo_caja(), D('85000'))
        self.assertContains(self.client.get(reverse('ingresos_egresos:gasto_list') + f'?categoria={cat.pk}&desde={self.hoy}'), 'Transporte')
        self.assertNotContains(self.client.get(reverse('ingresos_egresos:gasto_list') + '?desde=2999-01-01'), 'GAS-')


@override_settings(MEDIA_ROOT=MEDIA_TMP)
class ModalClienteTests(VistasTests):
    def test_boton_y_modal_segun_permiso_y_alta_rapida(self):
        vendedor = CustomUser.objects.create_user(username='ven', password='x', empresa=self.empresa, role='vendedor')
        self.entrar(vendedor)
        html = self.client.get(reverse('ingresos_egresos:ingreso_create')).content.decode()
        self.assertIn('data-bs-target="#modalNuevoCliente"', html)
        self.assertIn('id="formNuevoCliente"', html)
        self.assertIn('js/clients_modal.js', html)
        # el modal usa el endpoint existente y el cliente creado queda disponible para el ingreso
        r = self.client.post(reverse('clients:client_create_ajax'), {
            'tipo_persona': 'natural', 'tipo_identificacion': 'cedula_ciudadania',
            'documento': '9988', 'nombre': 'Rapido', 'apellido': 'Nuevo'})
        self.assertEqual(r.status_code, 200, r.content)
        cid = r.json()['cliente']['id']
        info = self.client.get(reverse('ingresos_egresos:cliente_info', args=[cid])).json()
        self.assertTrue(info['ok'])
        self.entrar(self.user)      # cajero: sin privilegio clientes.crear -> sin botón
        self.assertNotIn('data-bs-target="#modalNuevoCliente"',
                         self.client.get(reverse('ingresos_egresos:ingreso_create')).content.decode())


# ------------------------------------------- categorías personalizadas y buscador de proveedores
@override_settings(MEDIA_ROOT=MEDIA_TMP)
class CategoriasYProveedoresTests(VistasTests):
    def crear_cat(self, nombre, usuario=None):
        return self.client.post(reverse('ingresos_egresos:categoria_crear'), {'nombre': nombre},
                                HTTP_REFERER='/x/')

    def test_categorias_personalizadas_se_guardan_y_aparecen_en_el_selector(self):
        self.entrar(self.user)
        for nombre in ('Vale Luis Torres', 'Vale Ricardo Ramírez', 'Vale Ana', 'Vale Pedro'):
            r = self.crear_cat(nombre)
            self.assertEqual(r.status_code, 200)
            self.assertTrue(r.json()['creada'])
        from .models import CategoriaGasto
        self.assertEqual(CategoriaGasto.objects.filter(empresa=self.empresa, nombre__startswith='Vale').count(), 4)
        html = self.client.get(reverse('ingresos_egresos:gasto_create')).content.decode()
        for nombre in ('Vale Luis Torres', 'Vale Ricardo Ramírez'):
            self.assertIn(nombre, html)
        self.assertIn('Agregar categoría', html)
        # y se puede registrar un gasto con la categoría nueva
        cid = CategoriaGasto.objects.get(empresa=self.empresa, nombre='Vale Luis Torres').pk
        self.post_ingreso(valor='100000')
        r = self.client.post(reverse('ingresos_egresos:gasto_create'), {
            'categoria': cid, 'descripcion': 'Vale quincena', 'valor': '30000', 'fecha': self.hoy.isoformat(),
            'metodo_pago': self.efectivo.pk, 'referencia': 'v1'})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(Gasto.objects.get().categoria_id, cid)

    def test_no_duplica_categorias(self):
        self.entrar(self.user)
        a = self.crear_cat('Vale Luis Torres').json()
        b = self.crear_cat('  vale   LUIS torres ').json()
        self.assertEqual(a['id'], b['id'])
        self.assertFalse(b['creada'])
        from .models import CategoriaGasto
        self.assertEqual(CategoriaGasto.objects.filter(empresa=self.empresa, nombre__iexact='vale luis torres').count(), 1)

    def test_categorias_validan_y_son_por_empresa(self):
        self.entrar(self.user)
        self.assertEqual(self.crear_cat('a').status_code, 400)
        self.assertEqual(self.crear_cat('x' * 81).status_code, 400)
        self.crear_cat('Vale Exclusivo')
        # otra empresa puede tener el mismo nombre y no ve la de esta
        otro_user = CustomUser.objects.create_user(username='cajotra', password='x', empresa=self.otra, role='cajero')
        for cod in ('egresos',):
            m, _ = Modulo.objects.get_or_create(codigo=cod, defaults={'nombre': cod})
            EmpresaModulo.objects.update_or_create(empresa=self.otra, modulo=m, defaults={'activo': True})
        self.client.force_login(otro_user)
        ses = self.client.session; ses['empresa_activa_id'] = self.otra.pk; ses.save()
        html = self.client.get(reverse('ingresos_egresos:gasto_create')).content.decode()
        self.assertNotIn('Vale Exclusivo', html)
        r = self.crear_cat('Vale Exclusivo')
        self.assertTrue(r.json()['creada'])
        from .models import CategoriaGasto
        self.assertEqual(CategoriaGasto.objects.filter(nombre='Vale Exclusivo').count(), 2)
        self.assertEqual(len({c.empresa_id for c in CategoriaGasto.objects.filter(nombre='Vale Exclusivo')}), 2)

    def test_categoria_exige_permiso(self):
        self.entrar(self.tecnico)
        self.assertNotEqual(self.crear_cat('Vale X').status_code, 200)
        from .models import CategoriaGasto
        self.assertFalse(CategoriaGasto.objects.filter(nombre='Vale X').exists())

    def test_buscador_de_proveedores(self):
        for rs, nc, nit in (('Distribuciones Andes SAS', 'Andes', '900123456'), ('Papelería El Sol', '', '800555111'),
                            ('Repuestos Luna', 'Luna Motos', '901777222')):
            Proveedor.objects.create(empresa=self.empresa, razon_social=rs, nombre_comercial=nc, nit=nit)
        Proveedor.objects.create(empresa=self.empresa, razon_social='Andes Inactivo', nit='1', estado='inactivo')
        Proveedor.objects.create(empresa=self.otra, razon_social='Andes de Otra Empresa', nit='900123456')
        self.entrar(self.user)
        buscar = lambda q: self.client.get(reverse('ingresos_egresos:proveedor_buscar') + '?q=' + q).json()['resultados']
        self.assertEqual([p['nit'] for p in buscar('andes')], ['900123456'])          # razón social/nombre, sin inactivos ni ajenos
        self.assertEqual([p['razon_social'] for p in buscar('Luna%20Motos')], ['Repuestos Luna'])   # nombre comercial
        self.assertEqual([p['razon_social'] for p in buscar('555111')], ['Papelería El Sol'])       # NIT
        self.assertEqual(buscar('a'), [])                                                    # mínimo 2 caracteres
        self.assertEqual(buscar('zzzz'), [])

    def test_formulario_no_carga_lista_de_proveedores_y_permite_gasto_sin_proveedor(self):
        prov = Proveedor.objects.create(empresa=self.empresa, razon_social='Proveedor Secreto SAS', nit='900999')
        self.entrar(self.user)
        html = self.client.get(reverse('ingresos_egresos:gasto_create')).content.decode()
        self.assertNotIn('Proveedor Secreto SAS', html)
        self.assertIn('Buscar proveedor', html)
        self.post_ingreso(valor='100000')
        cat = s.categorias_de(self.empresa).first()
        base = {'categoria': cat.pk, 'descripcion': 'Sin proveedor', 'valor': '1000', 'fecha': self.hoy.isoformat(),
                'metodo_pago': self.efectivo.pk}
        self.client.post(reverse('ingresos_egresos:gasto_create'), {**base, 'referencia': 'sp'})
        self.client.post(reverse('ingresos_egresos:gasto_create'), {**base, 'descripcion': 'Con proveedor',
                                                                    'proveedor': prov.pk, 'referencia': 'cp'})
        self.assertIsNone(Gasto.objects.get(descripcion='Sin proveedor').proveedor)
        self.assertEqual(Gasto.objects.get(descripcion='Con proveedor').proveedor, prov)

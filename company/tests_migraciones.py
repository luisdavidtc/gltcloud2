from datetime import timedelta
from decimal import Decimal
from io import BytesIO
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from openpyxl import load_workbook

from accounting.models import AsientoContable
from accounting.services import sembrar_plan_cuentas
from clients.models import Client
from creditos.models import Credito
from providers.models import Proveedor
from purchases.models import CuentaPorPagar
from sales.models import Sale
from tenants.models import Empresa

from . import tesoreria
from .migraciones_servicio import cargar_lote, confirmar_lote, validar_lote
from .models import Company, MigracionEmpresa, MovimientoMetodoPago

T = MigracionEmpresa.Tipo


class MigracionesTests(TestCase):
    def setUp(self):
        self.empresa = Empresa.objects.create(nombre_comercial='Origen de prueba', nit='900997124-2', estado='activa')
        self.otra = Empresa.objects.create(nombre_comercial='Otra empresa de prueba', nit='900997125-1', estado='activa')
        self.admin = get_user_model().objects.create_user(
            username='migrador_pruebas', empresa=self.empresa, role='admin', es_dueno=True,
        )
        self.fecha = timezone.localdate() - timedelta(days=1)
        self.client.force_login(self.admin)
        sesion = self.client.session
        sesion['empresa_activa_id'] = self.empresa.pk
        sesion.save()

    def lote(self, tipo, contenido):
        return cargar_lote(self.empresa, self.admin, tipo, 'origen.csv', contenido.encode('utf-8'), self.fecha)[0]

    def confirmar(self, lote, **kwargs):
        return confirmar_lote(lote.pk, self.empresa, self.admin, **kwargs)

    def test_carga_mapeo_correccion_normalizacion_y_reintento(self):
        url = reverse('company:migraciones')
        datos = 'IDENTIFICACIÓN;Nombres;Apellidos;Dirección;Correo;Teléfono;Departamento\n' \
                '0010; María   José ;Muñoz;Carrera  5 # 2;M.J@example.com;0300 15;Bogotá\n' \
                '0011;;Pérez;Calle 2;;;'
        respuesta = self.client.post(url, {
            'tipo': T.CLIENTES, 'archivo': SimpleUploadedFile('datos.csv', datos.encode('utf-8')),
        })
        lote = MigracionEmpresa.objects.get()
        self.assertRedirects(respuesta, reverse('company:migracion_detalle', args=[lote.pk]))
        self.assertContains(self.client.get(respuesta.url), 'Campos obligatorios')
        fila = reverse('company:migracion_fila', args=[lote.pk, 3])
        self.client.post(fila, {'documento': '0011', 'nombre': 'Ana', 'excluir': '1'})
        respuesta = self.client.post(respuesta.url, {'accion': 'confirmar'})
        self.assertContains(self.client.get(respuesta.url), 'Resultado final')
        cliente = Client.objects.get(empresa=self.empresa, documento='0010')
        self.assertEqual((cliente.nombre, cliente.apellido, cliente.direccion, cliente.departamento),
                         ('MARÍA JOSÉ', 'MUÑOZ', 'CR 5 # 2', 'BOGOTÁ'))
        self.assertEqual((cliente.email, cliente.telefono), ('M.J@example.com', '0300 15'))
        mismo, nuevo = cargar_lote(self.empresa, self.admin, T.CLIENTES, 'copia.csv', datos.encode('utf-8'), None)
        self.assertFalse(nuevo)
        self.assertEqual(mismo.pk, lote.pk)
        self.assertFalse(self.confirmar(lote)[1])
        self.assertFalse(Client.objects.filter(empresa=self.otra).exists())

    def test_proveedor_existente_solo_se_actualiza_con_autorizacion(self):
        previo = Proveedor.objects.create(empresa=self.empresa, nit='900-2', razon_social='Original')
        Proveedor.objects.create(empresa=self.otra, nit='900-2', razon_social='Ajeno')
        lote = self.lote(T.PROVEEDORES, 'nit;razon_social;condicion_pago_dias;cupo_credito\n900-2;Nuevo;45;250000\n777-1;Otro;30;70000')
        self.assertEqual(validar_lote(lote)[1]['advertencia'], 1)
        self.confirmar(lote)
        previo.refresh_from_db()
        self.assertEqual(previo.razon_social, 'Original')
        lote = self.lote(T.PROVEEDORES, 'nit;razon_social;condicion_pago_dias;cupo_credito\n900-2;Autorizado;45;250000')
        self.confirmar(lote, actualizar=True)
        previo.refresh_from_db()
        condiciones = previo.para_empresa(self.empresa)
        self.assertEqual((previo.razon_social, condiciones.condicion_pago_dias, condiciones.cupo_credito),
                         ('AUTORIZADO', 45, Decimal('250000.00')))
        self.assertEqual(Proveedor.objects.get(empresa=self.otra).razon_social, 'Ajeno')

    def test_saldos_operativos_y_apertura_generan_un_solo_asiento(self):
        cliente = Client.objects.create(empresa=self.empresa, documento='0100', nombre='Cliente')
        Proveedor.objects.create(empresa=self.empresa, nit='0200', razon_social='Proveedor')
        company = Company.para_empresa(self.empresa)
        tesoreria.asegurar_metodos_tesoreria(company)
        sembrar_plan_cuentas(self.empresa, self.admin)
        emision = self.fecha.isoformat()
        vence = (self.fecha + timedelta(days=30)).isoformat()
        self.confirmar(self.lote(T.COBRAR, f'tercero;factura;emision;vencimiento;saldo\n0100;FE-89;{emision};{vence};10000'))
        self.confirmar(self.lote(T.PAGAR, f'tercero;factura;emision;vencimiento;saldo\n0200;CP-25;{emision};{vence};5000'))
        self.confirmar(self.lote(T.TESORERIA, 'cuenta;saldo\ncaja-mayor;25000'))
        credito = Credito.objects.get(empresa=self.empresa)
        cuenta = CuentaPorPagar.objects.get(compra__empresa=self.empresa)
        self.assertEqual((credito.numero_factura_display, credito.saldo_pendiente), ('FE-89', Decimal('10000')))
        self.assertEqual(credito.venta.estado, Sale.Estado.APERTURA)
        self.assertEqual(cliente.para_empresa(self.empresa).saldo_utilizado, Decimal('10000'))
        self.assertEqual((cuenta.compra.numero_factura_proveedor, cuenta.saldo_pendiente), ('CP-25', Decimal('5000')))
        self.assertEqual(tesoreria.saldo(company.metodos_pago.get(codigo='caja-mayor')), Decimal('25000'))
        self.assertEqual(MovimientoMetodoPago.objects.get(metodo__company__empresa=self.empresa).origen, 'apertura')
        self.assertFalse(AsientoContable.objects.filter(empresa=self.empresa).exists())
        mala = self.lote(T.CONTABILIDAD, 'cuenta;debito;credito\n110505;25000;\n2205;;5000')
        with self.assertRaisesMessage(ValueError, 'débitos y créditos iguales'):
            self.confirmar(mala)
        buena = self.lote(T.CONTABILIDAD, 'cuenta;debito;credito\n110505;25000;\n130505;10000;\n2205;;5000\n3105;;30000')
        self.confirmar(buena)
        self.assertFalse(self.confirmar(buena)[1])
        asiento = AsientoContable.objects.get(empresa=self.empresa)
        self.assertEqual((asiento.total_debito, asiento.total_credito, asiento.estado),
                         (Decimal('35000'), Decimal('35000'), 'contabilizado'))
        repetida = self.lote(T.TESORERIA, 'cuenta;saldo;concepto\ncaja-mayor;25000;Otra carga')
        self.assertEqual(validar_lote(repetida)[1]['error'], 1)

    def test_fallo_en_la_segunda_fila_revierte_el_lote(self):
        from .migraciones_servicio import _guardar_catalogo

        lote = self.lote(T.CLIENTES, 'documento;nombre\n017;Ana\n018;Pedro')
        def importar_primera(lote, usuario, datos):
            if datos['datos']['documento'] == '018':
                raise ValueError('fallo forzado')
            return _guardar_catalogo(lote, usuario, datos)

        with patch('company.migraciones_servicio._guardar_catalogo', side_effect=importar_primera):
            with self.assertRaisesMessage(ValueError, 'fallo forzado'):
                self.confirmar(lote)
        self.assertFalse(Client.objects.filter(empresa=self.empresa).exists())
        lote.refresh_from_db()
        self.assertEqual(lote.estado, MigracionEmpresa.Estado.BORRADOR)

    def test_plantilla_excel_y_aislamiento_por_lote(self):
        respuesta = self.client.get(reverse('company:migracion_plantilla', args=[T.CLIENTES]))
        libro = load_workbook(BytesIO(b''.join(respuesta.streaming_content)))
        self.assertEqual(libro.worksheets[0]['A1'].value, 'documento')
        self.assertEqual(libro.worksheets[0].column_dimensions['A'].number_format, '@')
        libro.worksheets[0].cell(2, 1, '0042')
        libro.worksheets[0].cell(2, 4, 'Luisa')
        buffer = BytesIO()
        libro.save(buffer)
        libro.close()
        lote, nuevo = cargar_lote(self.empresa, self.admin, T.CLIENTES, 'clientes.xlsx', buffer.getvalue(), None)
        self.assertTrue(nuevo)
        otro, _ = cargar_lote(self.otra, self.admin, T.CLIENTES, 'clientes.xlsx', buffer.getvalue(), None)
        self.assertEqual(self.client.get(reverse('company:migracion_detalle', args=[otro.pk])).status_code, 404)
        self.confirmar(lote)
        self.assertEqual(Client.objects.get(empresa=self.empresa).documento, '0042')

import uuid
from datetime import timedelta
from decimal import Decimal
from tempfile import TemporaryDirectory

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounting.models import AsientoContable, CuentaContable
from accounting.services import asegurar_periodo_actual, obtener_o_crear_config, sembrar_plan_cuentas
from company import tesoreria
from company.models import Company
from inventory.models import Category, Product, TipoIVA
from platform_admin.models import EmpresaModulo, Modulo
from providers.models import Proveedor
from tenants.models import Empresa

from . import anulaciones, pagos, services
from .models import ActivoFijoCompra, Compra, CuentaPorPagar, ItemCompra


class GestionComprasTests(TestCase):
    def setUp(self):
        self.empresa = Empresa.objects.create(nombre_comercial='Compras', nit='29012345', estado='activa')
        self.admin = get_user_model().objects.create_user(
            username='gcompras', empresa=self.empresa, role='admin', es_dueno=True,
        )
        self.client.force_login(self.admin)
        for codigo in ('compras', 'inventario', 'contabilidad'):
            modulo, _ = Modulo.objects.get_or_create(codigo=codigo, defaults={'nombre': codigo})
            EmpresaModulo.objects.update_or_create(empresa=self.empresa, modulo=modulo, defaults={'activo': True})
        self.proveedor = Proveedor.objects.create(empresa=self.empresa, razon_social='Suministros', nit='29012346')
        categoria = Category.objects.create(empresa=self.empresa, nombre='General')
        self.producto = Product.objects.create(empresa=self.empresa, categoria=categoria, nombre='Mouse', codigo='MOUSE')
        self.producto.para_empresa(self.empresa)
        company = Company.para_empresa(self.empresa)
        tesoreria.asegurar_metodos_tesoreria(company)
        self.banco = company.metodos_pago.get(codigo='banco-bancolombia')
        self.hoy = timezone.localdate()

    def compra_credito(self, activo=False):
        compra = Compra.objects.create(
            empresa=self.empresa, proveedor=self.proveedor, creado_por=self.admin, forma_pago=Compra.FormaPago.CREDITO,
            costos_incluyen_iva=True, fecha_documento=self.hoy, vencimiento_documento=self.hoy + timedelta(days=5),
        )
        ItemCompra.objects.create(compra=compra, producto=self.producto, cantidad=2,
                                  costo_unitario=127, iva_porcentaje=19, otro_impuesto_porcentaje=8,
                                  es_activo_fijo=activo)
        return services.confirmar_compra(compra, usuario=self.admin)

    def test_pago_parcial_idempotente_reversa_y_asientos(self):
        sembrar_plan_cuentas(self.empresa)
        cfg = obtener_o_crear_config(self.empresa)
        for campo, codigo in (
            ('cuenta_inventario_compras', '1435'), ('cuenta_iva_descontable', '135515'),
            ('cuenta_banco', '111005'), ('cuenta_proveedores', '2205'),
        ):
            setattr(cfg, campo, CuentaContable.objects.get(empresa=self.empresa, codigo=codigo))
        cfg.save()
        asegurar_periodo_actual(self.empresa)
        compra = self.compra_credito()
        cuenta = CuentaPorPagar.objects.get(compra=compra)
        self.assertEqual((compra.total, compra.iva_valor, compra.otros_impuestos), (254, 38, 16))
        self.assertEqual(cuenta.fecha_vencimiento, self.hoy + timedelta(days=5))
        self.assertEqual(self.producto.para_empresa(self.empresa).precio_compra, Decimal(108))
        tesoreria.registrar(self.banco, 'ingreso', 300, 'Saldo de prueba')
        datos = {'valor': Decimal(100), 'metodo': self.banco, 'referencia': uuid.uuid4()}
        abono, creado = pagos.registrar(self.empresa, self.admin, compra.pk, **datos)
        self.assertTrue(creado)
        self.assertFalse(pagos.registrar(self.empresa, self.admin, compra.pk, **datos)[1])
        compra.refresh_from_db()
        self.assertEqual(compra.estado_pago, Compra.EstadoPago.PARCIAL)
        self.assertEqual(tesoreria.saldo(self.banco), 200)
        with self.assertRaisesMessage(ValueError, 'supera el saldo'):
            pagos.registrar(self.empresa, self.admin, compra.pk, valor=Decimal(155), metodo=self.banco, referencia=uuid.uuid4())
        pagos.registrar(self.empresa, self.admin, compra.pk, valor=None, metodo=None, referencia=uuid.uuid4(),
                        reversa_id=abono.pk, nota='Abono equivocado')
        cuenta.refresh_from_db()
        self.assertEqual(cuenta.saldo_pendiente, 254)
        self.assertEqual(tesoreria.saldo(self.banco), 300)
        self.assertEqual(AsientoContable.objects.filter(empresa=self.empresa, origen='compra').count(), 3)

    def test_activo_fijo_y_reversa_de_mercancia(self):
        compra_activo = self.compra_credito(activo=True)
        activo = ActivoFijoCompra.objects.get(empresa=self.empresa)
        self.assertEqual(activo.item.compra, compra_activo)
        self.assertEqual(activo.costo_adquisicion, 254)
        self.assertEqual(self.producto.para_empresa(self.empresa).stock, 0)
        compra = self.compra_credito()
        self.assertEqual(self.producto.para_empresa(self.empresa).stock, 2)
        anulaciones.anular(self.empresa, self.admin, compra.pk, 'Compra duplicada')
        self.assertEqual(self.producto.para_empresa(self.empresa).stock, 0)
        self.assertEqual(CuentaPorPagar.objects.get(compra=compra).estado, CuentaPorPagar.Estado.ANULADA)
        self.assertContains(self.client.get(reverse('purchases:activos')), compra_activo.numero)

    def test_compra_nueva_con_y_sin_iva_usa_las_tarifas_de_cada_producto(self):
        sembrar_plan_cuentas(self.empresa)
        cfg = obtener_o_crear_config(self.empresa)
        for campo, codigo in (
            ('cuenta_inventario_compras', '1435'), ('cuenta_iva_descontable', '135515'),
            ('cuenta_proveedores', '2205'),
        ):
            setattr(cfg, campo, CuentaContable.objects.get(empresa=self.empresa, codigo=codigo))
        cfg.save()
        asegurar_periodo_actual(self.empresa)
        reducido = Product.objects.create(
            empresa=self.empresa, categoria=self.producto.categoria, nombre='Tarifa reducida',
            codigo='RED', impuesto_compra_porcentaje=5,
        )
        excluido = Product.objects.create(
            empresa=self.empresa, categoria=self.producto.categoria, nombre='Excluido',
            codigo='EX', tipo_iva_compra=TipoIVA.EXCLUIDO,
        )
        productos = [self.producto, reducido, excluido]
        url = reverse('purchases:purchase_create')
        self.assertContains(self.client.get(url), '¿El precio incluye IVA?')

        for modo, costos, subtotal in (
            ('1', ['119', '105', '100'], 324), ('0', ['100', '100', '100'], 300),
        ):
            with self.subTest(modo=modo):
                respuesta = self.client.post(url, {
                    'proveedor': self.proveedor.pk, 'forma_pago': 'credito', 'accion': 'confirmar',
                    'fecha_documento': self.hoy, 'numero_factura_proveedor': f'IVA-{modo}',
                    'descuento_porcentaje': '10', 'iva_porcentaje': '19', 'costos_incluyen_iva': modo,
                    'producto_id': [producto.pk for producto in productos], 'cantidad': ['1'] * 3,
                    'costo_unitario': costos, 'descuento_item': ['0'] * 3,
                    'iva_item': ['19', '5', '0'], 'otro_impuesto_item': ['0'] * 3,
                })
                self.assertEqual(respuesta.status_code, 302)
                compra = Compra.objects.get(empresa=self.empresa, numero_factura_proveedor=f'IVA-{modo}')
                self.assertEqual(compra.costos_incluyen_iva, modo == '1')
                self.assertEqual(compra.subtotal, subtotal)
                self.assertEqual((compra.iva_valor, compra.total), (Decimal('21.60'), Decimal('291.60')))
                self.assertEqual(CuentaPorPagar.objects.get(compra=compra).saldo_pendiente, compra.total)
                asiento = AsientoContable.objects.get(empresa=self.empresa, origen_id=compra.pk, origen='compra')
                self.assertEqual(asiento.lineas.get(cuenta=cfg.cuenta_inventario_compras).debito, 270)
                self.assertEqual(asiento.lineas.get(cuenta=cfg.cuenta_iva_descontable).debito, compra.iva_valor)
                self.assertEqual(asiento.lineas.get(cuenta=cfg.cuenta_proveedores).credito, compra.total)
                for producto in productos:
                    self.assertEqual(producto.para_empresa(self.empresa).precio_compra, 90)

    def test_registro_con_adjunto_panel_y_exportaciones(self):
        with TemporaryDirectory() as carpeta, self.settings(MEDIA_ROOT=carpeta):
            respuesta = self.client.post(reverse('purchases:purchase_create'), {
                'proveedor': self.proveedor.pk, 'forma_pago': 'credito', 'accion': 'confirmar',
                'numero_factura_proveedor': 'FC-123', 'tipo_documento': 'equivalente', 'fecha_documento': self.hoy,
                'descuento_porcentaje': '0', 'iva_porcentaje': '0',
                'producto_id': [self.producto.pk], 'cantidad': ['1'], 'costo_unitario': ['100'],
                'descuento_item': ['0'], 'adjunto': SimpleUploadedFile('factura.pdf', b'%PDF-1.4 documento'),
            })
            self.assertEqual(respuesta.status_code, 302)
            compra = Compra.objects.get(empresa=self.empresa)
            url = reverse('purchases:adjunto', args=[compra.adjuntos.get().pk])
            descarga = self.client.get(url)
            self.assertTrue(b''.join(descarga.streaming_content).startswith(b'%PDF'))
            descarga.close()
            panel = reverse('purchases:gestion')
            self.assertContains(self.client.get(panel), 'FC-123')
            self.assertContains(self.client.get(panel), 'Panel de compras')
            self.assertTrue(self.client.get(panel, {'exportar': 'pdf'}).content.startswith(b'%PDF'))
            self.assertTrue(self.client.get(panel, {'exportar': 'excel'}).content.startswith(b'PK'))

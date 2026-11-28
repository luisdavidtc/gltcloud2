from datetime import date
from decimal import Decimal
import uuid

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse

from accounting.models import AsientoContable, CuentaContable
from accounting.services import obtener_o_crear_config
from accounting.services_movimientos import anular_asiento
from company import tesoreria
from company.models import Company
from inventory.models import Category, Product
from platform_admin.models import EmpresaModulo, Modulo
from providers.models import Proveedor
from purchases import pagos
from purchases.models import Compra, ItemCompra
from purchases.services import confirmar_compra
from tenants.models import Empresa

from . import services
from .models import Activo, Categoria


class ActivosTests(TestCase):
    def setUp(self):
        self.empresa = Empresa.objects.create(nombre_comercial='Activos Prueba', nit='812001', estado='activa')
        self.admin = get_user_model().objects.create_user(username='activos_admin', empresa=self.empresa,
                                                          role='admin', es_dueno=True)
        for codigo in ('compras', 'contabilidad'):
            modulo, _ = Modulo.objects.get_or_create(codigo=codigo, defaults={'nombre': codigo})
            EmpresaModulo.objects.update_or_create(empresa=self.empresa, modulo=modulo, defaults={'activo': True})
        cuentas = {}
        for campo, codigo, naturaleza in (
            ('cuenta_activo', '1524', 'debito'), ('cuenta_acumulada', '1592', 'credito'),
            ('cuenta_depreciacion', '5160', 'debito'), ('cuenta_apertura', '3105', 'credito'),
            ('cuenta_baja', '5395', 'debito'), ('cuenta_proveedores', '2205', 'credito'),
            ('cuenta_iva_descontable', '135515', 'debito'), ('cuenta_banco', '111005', 'debito'),
        ):
            cuentas[campo] = CuentaContable.objects.create(empresa=self.empresa, codigo=codigo, nombre=campo,
                                                           clase=codigo[0], naturaleza=naturaleza, acepta_movimiento=True)
        self.categoria = Categoria.objects.create(empresa=self.empresa, codigo='equipos', nombre='Equipos', vida_meses=12,
                                                  **{k: cuentas[k] for k in ('cuenta_activo', 'cuenta_acumulada',
                                                     'cuenta_depreciacion', 'cuenta_apertura', 'cuenta_baja')})
        config = obtener_o_crear_config(self.empresa)
        config.cuenta_proveedores = cuentas['cuenta_proveedores']
        config.cuenta_iva_descontable = cuentas['cuenta_iva_descontable']
        config.cuenta_banco = cuentas['cuenta_banco']
        config.save()

    def test_adquisicion_y_abono_comparten_contabilidad_sin_duplicar(self):
        proveedor = Proveedor.objects.create(empresa=self.empresa, razon_social='Proveedor', nit='812002')
        categoria = Category.objects.create(empresa=self.empresa, nombre='General')
        producto = Product.objects.create(empresa=self.empresa, categoria=categoria, nombre='Equipo', codigo='EQ')
        compra = Compra.objects.create(empresa=self.empresa, proveedor=proveedor, creado_por=self.admin,
                                       forma_pago='credito', numero_factura_proveedor='A-10', fecha_documento=date(2024, 1, 1))
        ItemCompra.objects.create(compra=compra, producto=producto, cantidad=1, costo_unitario=1000, iva_porcentaje=19,
                                  es_activo_fijo=True, categoria_activo=self.categoria, serie_activo='SERIE')
        confirmar_compra(compra, usuario=self.admin)
        activo = Activo.objects.get(empresa=self.empresa)
        self.assertEqual(activo.costo, Decimal(1000))
        self.assertEqual(activo.compra_origen.item.compra, compra)
        self.assertEqual(producto.para_empresa(self.empresa).stock, 0)
        asiento = AsientoContable.objects.get(empresa=self.empresa, origen_modelo='purchases.Compra', origen_id=compra.pk)
        self.assertEqual(asiento.lineas.get(cuenta=self.categoria.cuenta_activo).debito, activo.costo)
        with self.assertRaises(ValueError):
            confirmar_compra(compra, usuario=self.admin)
        with self.assertRaisesMessage(ValueError, 'módulo de Compras'):
            anular_asiento(asiento, self.admin)
        empresa = Company.para_empresa(self.empresa)
        tesoreria.asegurar_metodos_tesoreria(empresa)
        banco = empresa.metodos_pago.get(codigo='banco-bancolombia')
        tesoreria.registrar(banco, 'ingreso', 1000, 'Saldo de prueba')
        referencia = uuid.uuid4()
        datos = {'valor': Decimal(100), 'metodo': banco, 'referencia': referencia}
        abono, creado = pagos.registrar(self.empresa, self.admin, compra.pk, **datos)
        self.assertTrue(creado)
        self.assertFalse(pagos.registrar(self.empresa, self.admin, compra.pk, **datos)[1])
        self.assertTrue(AsientoContable.objects.filter(empresa=self.empresa, origen_modelo='purchases.AbonoCuentaPorPagar',
                                                      origen_id=abono.pk).exists())

    def test_migracion_depreciacion_baja_e_idempotencia(self):
        cabecera = ';'.join(services.COLUMNAS)
        archivo = (cabecera + '\nA1;Equipo;equipos;2024-01-01;1200;12;lineal;0;;600;2024-07-02;S1;Oficina;'
                   '\nA2;Impresora;equipos;2023-01-01;120;12;lineal;0;120;0;2024-07-02;S2;Oficina;').encode()
        self.assertEqual(services.importar(self.empresa, self.admin, 'lote.csv', archivo), (2, 0))
        self.assertEqual(services.importar(self.empresa, self.admin, 'lote.csv', archivo), (0, 2))
        self.assertFalse(Compra.objects.filter(empresa=self.empresa).exists())
        activo, depreciado = Activo.objects.filter(empresa=self.empresa).order_by('codigo')
        self.assertEqual(activo.acumulada_inicial, 600)
        self.assertEqual(activo.valor_libros, 600)
        self.assertTrue(depreciado.totalmente_depreciado)
        self.assertIsNone(depreciado.fecha_baja)
        propuesta = services.proponer(self.empresa, activo.pk, date(2024, 7, 31))
        self.assertEqual(activo.valor_libros, 600)
        self.assertEqual(services.aprobar(self.empresa, self.admin, activo.pk, propuesta.pk).pk, propuesta.pk)
        services.aprobar(self.empresa, self.admin, activo.pk, propuesta.pk)
        self.assertTrue(activo.valor_libros < 600)
        services.baja(self.empresa, self.admin, activo.pk, date(2024, 8, 15), 'Retiro')
        activo.refresh_from_db()
        self.assertEqual(activo.valor_libros, 0)
        self.assertEqual(AsientoContable.objects.filter(empresa=self.empresa, origen_modelo='activos.baja').count(), 1)

    def test_reportes_exportan_archivos(self):
        contador = get_user_model().objects.create_user(username='activos_contador', empresa=self.empresa, role='contador')
        self.client.force_login(contador)
        self.assertContains(self.client.get(reverse('activos:listado')), 'No hay activos')
        for formato, magic in (('xlsx', b'PK'), ('pdf', b'%PDF')):
            respuesta = self.client.get(reverse('activos:exportar', args=[formato]))
            self.assertEqual(respuesta.status_code, 200)
            contenido = b''.join(respuesta.streaming_content) if respuesta.streaming else respuesta.content
            self.assertTrue(contenido.startswith(magic))
            respuesta.close()

    def test_suma_de_digitos_y_contabilizacion_programada_segun_categoria(self):
        cabecera = ';'.join(services.COLUMNAS)
        archivo = (cabecera + '\nA3;Equipo;equipos;2022-01-01;1200;24;suma_digitos;0;;400;2023-01-01;S3;Oficina;').encode()
        services.importar(self.empresa, self.admin, 'lote.csv', archivo)
        activo = Activo.objects.get(empresa=self.empresa)
        self.assertEqual(activo.acumulada_inicial, Decimal('800.00'))
        call_command('preparar_depreciacion_activos', empresa=self.empresa.pk, usuario=self.admin.username)
        propuesta = activo.depreciaciones.get()
        self.assertIsNone(propuesta.asiento_id)
        self.categoria.contabilizar_automaticamente = True
        self.categoria.save(update_fields=['contabilizar_automaticamente'])
        call_command('preparar_depreciacion_activos', empresa=self.empresa.pk, usuario=self.admin.username)
        propuesta.refresh_from_db()
        self.assertIsNotNone(propuesta.asiento_id)
        self.assertEqual(propuesta.aprobada_por_id, self.admin.pk)

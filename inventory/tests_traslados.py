"""
Pruebas de la Fase 2 de sucursales: traslados de inventario con
confirmación (solicitar → confirmar / rechazar / cancelar).
"""

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from inventory import services
from inventory.models import Category, Product, ProductoEmpresa, TransferenciaInventario
from platform_admin.models import EmpresaModulo, Modulo
from tenants.models import Empresa

CustomUser = get_user_model()
E = TransferenciaInventario.Estado


class TrasladosConfirmacionTests(TestCase):

    def setUp(self):
        self.matriz = Empresa.objects.create(nombre_comercial='Matriz', nit='900300300-1', es_principal=True)
        self.bogota = Empresa.objects.create(nombre_comercial='Bogota', nit='900300300-2', empresa_principal=self.matriz)
        self.cali = Empresa.objects.create(nombre_comercial='Cali', nit='900300300-3', empresa_principal=self.matriz)
        self.ajena = Empresa.objects.create(nombre_comercial='Ajena', nit='900400400-1')

        modulo, _ = Modulo.objects.get_or_create(codigo='inventario', defaults={'nombre': 'Inventario'})
        for e in (self.matriz, self.bogota, self.cali, self.ajena):
            EmpresaModulo.objects.create(empresa=e, modulo=modulo, activo=True)

        self.dueno = CustomUser.objects.create_user(
            username='dueno', password='x', role='admin', empresa=self.matriz, email='d@m.com')
        self.bodega_bogota = CustomUser.objects.create_user(
            username='bodega', password='x', role='inventario', empresa=self.bogota, email='b@b.com')
        self.vendedor_bogota = CustomUser.objects.create_user(
            username='vend', password='x', role='vendedor', empresa=self.bogota, email='v@b.com')
        self.admin_cali = CustomUser.objects.create_user(
            username='admcali', password='x', role='admin', empresa=self.cali, email='a@c.com')

        cat = Category.objects.create(empresa=self.matriz, nombre='General')
        self.producto = Product.objects.create(
            empresa=self.matriz, codigo='P1', nombre='Cable HDMI', categoria=cat,
            precio_compra=1000, precio_venta=2000,
        )
        ProductoEmpresa.objects.create(producto=self.producto, empresa=self.matriz, stock=10, costo_promedio=1000)
        ProductoEmpresa.objects.create(producto=self.producto, empresa=self.bogota, stock=2, costo_promedio=800)
        ProductoEmpresa.objects.create(producto=self.producto, empresa=self.cali, stock=0)

    # helpers
    def stock(self, empresa):
        return ProductoEmpresa.objects.get(producto=self.producto, empresa=empresa).stock

    def entrar(self, usuario, empresa):
        self.client.force_login(usuario)
        s = self.client.session
        s['empresa_activa_id'] = empresa.pk
        s.save()

    def solicitar(self, cantidad=4, destino=None):
        return services.solicitar_traslado(
            self.producto, self.matriz, destino or self.bogota, cantidad, self.dueno)

    # --- servicio ---
    def test_solicitar_descuenta_origen_y_no_suma_destino(self):
        t = self.solicitar(4)
        self.assertEqual(t.estado, E.PENDIENTE)
        self.assertEqual(self.stock(self.matriz), 6)
        self.assertEqual(self.stock(self.bogota), 2)

    def test_confirmar_suma_destino_con_costo_promedio(self):
        t = self.solicitar(4)  # costo 1000
        services.confirmar_recepcion(t, self.bodega_bogota, self.bogota)
        t.refresh_from_db()
        self.assertEqual(t.estado, E.COMPLETADA)
        self.assertEqual(t.resuelta_por, self.bodega_bogota)
        self.assertEqual(self.stock(self.bogota), 6)
        # (2*800 + 4*1000) / 6 = 933.33
        pe = ProductoEmpresa.objects.get(producto=self.producto, empresa=self.bogota)
        self.assertEqual(str(pe.costo_promedio), '933.33')
        self.assertEqual(self.stock(self.matriz), 6)

    def test_doble_confirmacion_no_suma_dos_veces(self):
        t = self.solicitar(4)
        services.confirmar_recepcion(t, self.bodega_bogota, self.bogota)
        with self.assertRaises(ValueError):
            services.confirmar_recepcion(t, self.bodega_bogota, self.bogota)
        self.assertEqual(self.stock(self.bogota), 6)

    def test_rechazar_devuelve_stock_al_origen(self):
        t = self.solicitar(4)
        services.rechazar_recepcion(t, self.bodega_bogota, self.bogota, 'Llegó dañado')
        t.refresh_from_db()
        self.assertEqual(t.estado, E.CANCELADA)
        self.assertIn('Llegó dañado', t.motivo_rechazo)
        self.assertEqual(self.stock(self.matriz), 10)
        self.assertEqual(self.stock(self.bogota), 2)

    def test_rechazar_exige_motivo(self):
        t = self.solicitar(4)
        with self.assertRaises(ValueError):
            services.rechazar_recepcion(t, self.bodega_bogota, self.bogota, '   ')
        t.refresh_from_db()
        self.assertEqual(t.estado, E.PENDIENTE)

    def test_cancelar_por_origen_devuelve_stock_y_luego_no_se_confirma(self):
        t = self.solicitar(4)
        services.cancelar_traslado(t, self.dueno, self.matriz, 'Error de digitación')
        self.assertEqual(self.stock(self.matriz), 10)
        with self.assertRaises(ValueError):
            services.confirmar_recepcion(t, self.bodega_bogota, self.bogota)
        self.assertEqual(self.stock(self.bogota), 2)

    def test_solo_el_destino_confirma_y_solo_el_origen_cancela(self):
        t = self.solicitar(4, destino=self.bogota)
        with self.assertRaises(ValueError):
            services.confirmar_recepcion(t, self.admin_cali, self.cali)
        with self.assertRaises(ValueError):
            services.cancelar_traslado(t, self.bodega_bogota, self.bogota)

    def test_validaciones_de_solicitud(self):
        with self.assertRaises(ValueError):  # stock insuficiente
            self.solicitar(11)
        with self.assertRaises(ValueError):  # cantidad 0
            self.solicitar(0)
        with self.assertRaises(ValueError):  # destino ajeno al grupo
            services.solicitar_traslado(self.producto, self.matriz, self.ajena, 1, self.dueno)
        with self.assertRaises(ValueError):  # mismo origen y destino
            services.solicitar_traslado(self.producto, self.matriz, self.matriz, 1, self.dueno)
        self.assertEqual(self.stock(self.matriz), 10)
        self.assertFalse(TransferenciaInventario.objects.exists())

    def test_producto_no_habilitado_en_destino_se_asigna_automaticamente(self):
        """Si el producto existe en el catálogo maestro pero no está
        habilitado en la sucursal destino, el traslado lo asigna solo
        (crea ProductoEmpresa) sin duplicar el Product ni generar código
        nuevo. El stock del origen se descuenta; el destino sigue en 0
        hasta confirmar la recepción."""
        ProductoEmpresa.objects.filter(producto=self.producto, empresa=self.cali).delete()
        self.assertFalse(
            ProductoEmpresa.objects.filter(producto=self.producto, empresa=self.cali).exists()
        )

        t = self.solicitar(1, destino=self.cali)

        # Mismo producto maestro (no se creó otro ni cambió el código)
        self.assertEqual(t.producto_id, self.producto.pk)
        self.assertEqual(t.producto.codigo, 'P1')
        self.assertEqual(t.estado, E.PENDIENTE)
        self.assertEqual(self.stock(self.matriz), 9)

        # Se creó la disponibilidad en Cali
        pe_cali = ProductoEmpresa.objects.get(producto=self.producto, empresa=self.cali)
        self.assertTrue(pe_cali.activo)
        self.assertEqual(pe_cali.stock, 0)  # aún no confirmado

        # Tras confirmar, el stock entra y no se duplica el producto
        services.confirmar_recepcion(t, self.admin_cali, self.cali)
        pe_cali.refresh_from_db()
        self.assertEqual(pe_cali.stock, 1)
        self.assertEqual(Product.objects.filter(codigo='P1').count(), 1)

    # --- vistas ---
    def test_flujo_completo_por_vistas(self):
        self.entrar(self.dueno, self.matriz)
        resp = self.client.post(reverse('inventory:traslado_create'), {
            'destino': self.bogota.pk, 'linea_producto': [self.producto.pk],
            'linea_cantidad': [3], 'observaciones': 'Reposición',
        })
        self.assertEqual(resp.status_code, 302)
        t = TransferenciaInventario.objects.get()
        self.assertEqual(t.estado, E.PENDIENTE)
        self.assertEqual(self.stock(self.matriz), 7)

        self.entrar(self.bodega_bogota, self.bogota)
        resp = self.client.get(reverse('inventory:traslado_list'))
        self.assertContains(resp, 'Cable HDMI')
        self.assertContains(resp, 'Confirmar')
        resp = self.client.post(reverse('inventory:traslado_confirmar', args=[t.pk]))
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(self.stock(self.bogota), 5)

    def test_dueno_confirma_estando_dentro_de_la_sucursal(self):
        t = self.solicitar(2)
        self.entrar(self.dueno, self.bogota)
        self.client.post(reverse('inventory:traslado_confirmar', args=[t.pk]))
        t.refresh_from_db()
        self.assertEqual(t.estado, E.COMPLETADA)
        self.assertEqual(self.stock(self.bogota), 4)

    def test_vendedor_no_puede_confirmar_ni_crear(self):
        t = self.solicitar(2)
        self.entrar(self.vendedor_bogota, self.bogota)
        self.assertEqual(self.client.post(reverse('inventory:traslado_confirmar', args=[t.pk])).status_code, 403)
        self.assertEqual(self.client.get(reverse('inventory:traslado_create')).status_code, 403)
        t.refresh_from_db()
        self.assertEqual(t.estado, E.PENDIENTE)

    def test_admin_de_sucursal_si_puede_enviar_desde_su_empresa(self):
        # Desde la fase 4 cualquier admin/inventario puede enviar desde SU empresa.
        self.entrar(self.admin_cali, self.cali)
        self.assertEqual(self.client.get(reverse('inventory:traslado_create')).status_code, 200)

    def test_otra_sucursal_no_ve_ni_opera_el_traslado_ajeno(self):
        t = self.solicitar(2, destino=self.bogota)
        self.entrar(self.admin_cali, self.cali)
        self.assertEqual(self.client.post(reverse('inventory:traslado_confirmar', args=[t.pk])).status_code, 404)
        resp = self.client.get(reverse('inventory:traslado_list') + '?vista=todos')
        self.assertNotContains(resp, 'Cable HDMI')

    def test_confirmar_por_get_no_hace_nada(self):
        t = self.solicitar(2)
        self.entrar(self.bodega_bogota, self.bogota)
        self.assertEqual(self.client.get(reverse('inventory:traslado_confirmar', args=[t.pk])).status_code, 405)
        t.refresh_from_db()
        self.assertEqual(t.estado, E.PENDIENTE)

    def test_rechazo_por_vista_exige_motivo(self):
        t = self.solicitar(2)
        self.entrar(self.bodega_bogota, self.bogota)
        self.client.post(reverse('inventory:traslado_rechazar', args=[t.pk]), {'motivo': ''})
        t.refresh_from_db()
        self.assertEqual(t.estado, E.PENDIENTE)
        self.client.post(reverse('inventory:traslado_rechazar', args=[t.pk]), {'motivo': 'No lo pedí'})
        t.refresh_from_db()
        self.assertEqual(t.estado, E.CANCELADA)
        self.assertEqual(self.stock(self.matriz), 10)

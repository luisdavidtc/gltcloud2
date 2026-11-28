"""
Prueba integral del módulo de sucursales (Fase 5): recorre el flujo
completo del dueño por las vistas reales — entrar a una sucursal, comprar
en la principal repartiendo a sucursales, confirmar/rechazar desde cada
sucursal, devolver mercancía a la principal — y verifica en CADA paso la
invariante clave: el stock total del grupo (stock en cada empresa + lo que
está en tránsito) nunca cambia salvo por las compras.
"""

from django.contrib.auth import get_user_model
from django.db.models import Sum
from django.test import TestCase
from django.urls import reverse

from inventory.models import Category, Product, ProductoEmpresa, TransferenciaInventario
from platform_admin.models import EmpresaModulo, Modulo
from providers.models import Proveedor
from purchases.models import Compra
from tenants.models import Empresa

CustomUser = get_user_model()
E = TransferenciaInventario.Estado


class FlujoCompletoSucursalesTests(TestCase):

    def setUp(self):
        self.matriz = Empresa.objects.create(nombre_comercial='Matriz', nit='901000000-1', es_principal=True)
        self.bogota = Empresa.objects.create(nombre_comercial='Bogota', nit='901000000-2', empresa_principal=self.matriz)
        self.cali = Empresa.objects.create(nombre_comercial='Cali', nit='901000000-3', empresa_principal=self.matriz)
        for codigo in ('compras', 'inventario'):
            modulo, _ = Modulo.objects.get_or_create(codigo=codigo, defaults={'nombre': codigo.title()})
            for e in (self.matriz, self.bogota, self.cali):
                EmpresaModulo.objects.get_or_create(empresa=e, modulo=modulo, defaults={'activo': True})

        mk = lambda u, r, e: CustomUser.objects.create_user(
            username=u, password='x', role=r, empresa=e, email=f'{u}@x.com')
        self.dueno = mk('dueno', 'admin', self.matriz)
        self.bodega_bogota = mk('bodega', 'inventario', self.bogota)

        cat = Category.objects.create(empresa=self.matriz, nombre='General')
        self.producto = Product.objects.create(
            empresa=self.matriz, codigo='P1', nombre='Mouse', categoria=cat, precio_compra=1000, precio_venta=2000)
        for e in (self.matriz, self.bogota, self.cali):
            ProductoEmpresa.objects.create(producto=self.producto, empresa=e, stock=0)
        self.proveedor = Proveedor.objects.create(empresa=self.matriz, razon_social='Prov SA', nit='800999000-1')
        self.comprado = 0

    # --- helpers ---
    def stock(self, empresa):
        return ProductoEmpresa.objects.get(producto=self.producto, empresa=empresa).stock

    def en_transito(self):
        return TransferenciaInventario.objects.filter(
            estado=E.PENDIENTE).aggregate(t=Sum('cantidad'))['t'] or 0

    def assert_conservado(self, paso):
        total = sum(self.stock(e) for e in (self.matriz, self.bogota, self.cali)) + self.en_transito()
        self.assertEqual(total, self.comprado, f'Se perdió o duplicó stock en el paso: {paso}')

    def entrar(self, usuario, empresa):
        self.client.force_login(usuario)
        s = self.client.session
        s['empresa_activa_id'] = empresa.pk
        s.save()

    def cambiar_empresa(self, empresa, destino=None):
        datos = {'empresa_id': empresa.pk}
        if destino:
            datos['next'] = destino
        return self.client.post(reverse('tenants:cambiar_empresa_activa'), datos)

    def post(self, nombre, *args, **datos):
        return self.client.post(reverse(nombre, args=args), datos)

    # --- el recorrido ---
    def test_recorrido_completo_del_dueno(self):
        # 1) El dueño ve sus sucursales y entra a una; ve el banner y puede volver.
        self.entrar(self.dueno, self.matriz)
        resp = self.client.get(reverse('company:sucursales'))
        self.assertContains(resp, 'Bogota')
        self.assertContains(resp, 'Cali')
        resp = self.cambiar_empresa(self.bogota, destino=reverse('dashboard:index'))
        self.assertEqual(resp.status_code, 302)
        resp = self.client.get(reverse('inventory:traslado_list'))
        self.assertContains(resp, 'Bogota')
        self.assertContains(resp, 'Volver a Matriz')
        self.cambiar_empresa(self.matriz)
        self.assertEqual(self.client.session['empresa_activa_id'], self.matriz.pk)

        # 2) Compra en la principal: 20 unidades, 8 para Bogotá y 5 para Cali.
        resp = self.post(
            'purchases:purchase_create', proveedor=self.proveedor.pk, forma_pago='credito',
            descuento_porcentaje='0', iva_porcentaje='0', accion='confirmar',
            producto_id=[self.producto.pk], cantidad=[20], costo_unitario=['1000'], descuento_item=['0'],
            reparto_producto=[self.producto.pk, self.producto.pk],
            reparto_sucursal=[self.bogota.pk, self.cali.pk], reparto_cantidad=[8, 5],
        )
        self.assertEqual(resp.status_code, 302)
        self.comprado = 20
        self.assertEqual(Compra.objects.get().estado, Compra.Estado.CONFIRMADA)
        self.assertEqual((self.stock(self.matriz), self.stock(self.bogota), self.stock(self.cali)), (7, 0, 0))
        self.assertEqual(self.en_transito(), 13)
        self.assert_conservado('compra repartida')

        # 3) Bogotá confirma (y un segundo clic no vuelve a sumar).
        t_bog = TransferenciaInventario.objects.get(empresa_destino=self.bogota)
        self.entrar(self.bodega_bogota, self.bogota)
        self.post('inventory:traslado_confirmar', t_bog.pk)
        self.post('inventory:traslado_confirmar', t_bog.pk)
        self.assertEqual(self.stock(self.bogota), 8)
        self.assert_conservado('Bogotá confirma (doble clic)')

        # 4) El dueño entra a Cali y rechaza con motivo: el stock vuelve a la principal.
        t_cali = TransferenciaInventario.objects.get(empresa_destino=self.cali)
        self.entrar(self.dueno, self.matriz)
        self.cambiar_empresa(self.cali)
        self.post('inventory:traslado_rechazar', t_cali.pk, motivo='No lo necesito')
        self.assertEqual((self.stock(self.matriz), self.stock(self.cali)), (12, 0))
        self.assert_conservado('Cali rechaza')

        # 5) Bogotá devuelve 3 a la principal en un traslado manual; el dueño lo confirma.
        self.entrar(self.bodega_bogota, self.bogota)
        resp = self.post(
            'inventory:traslado_create', destino=self.matriz.pk, observaciones='Devolución',
            linea_producto=[self.producto.pk], linea_cantidad=[3],
        )
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(self.stock(self.bogota), 5)
        self.assert_conservado('Bogotá envía a la principal')
        t_dev = TransferenciaInventario.objects.get(empresa_origen=self.bogota)
        self.entrar(self.dueno, self.matriz)
        self.post('inventory:traslado_confirmar', t_dev.pk)

        # 6) Estado final y trazabilidad completa.
        self.assertEqual((self.stock(self.matriz), self.stock(self.bogota), self.stock(self.cali)), (15, 5, 0))
        self.assert_conservado('estado final')
        self.assertEqual(self.en_transito(), 0)
        estados = sorted(TransferenciaInventario.objects.values_list('estado', flat=True))
        self.assertEqual(estados, [E.CANCELADA, E.COMPLETADA, E.COMPLETADA])
        self.assertFalse(TransferenciaInventario.objects.filter(resuelta_por__isnull=True).exists())

    def test_invariante_con_lotes_cancelaciones_y_rechazos(self):
        from inventory import services
        pe = ProductoEmpresa.objects.get(producto=self.producto, empresa=self.matriz)
        pe.stock = 30
        pe.save()
        self.comprado = 30

        lote_a = services.solicitar_traslado_multiple(self.matriz, self.bogota, [(self.producto, 10)], self.dueno)
        lote_b = services.solicitar_traslado_multiple(self.matriz, self.cali, [(self.producto, 7)], self.dueno)
        self.assert_conservado('dos envíos')
        services.confirmar_lote(lote_a[0].lote, self.bodega_bogota, self.bogota)
        self.assert_conservado('confirma A')
        t_c = services.solicitar_traslado(self.producto, self.bogota, self.cali, 4, self.bodega_bogota)
        self.assert_conservado('Bogotá → Cali')
        services.cancelar_traslado(t_c, self.bodega_bogota, self.bogota, 'Error')
        self.assert_conservado('cancela Bogotá → Cali')
        services.rechazar_lote(lote_b[0].lote, self.dueno, self.cali, 'Sobra')
        self.assert_conservado('Cali rechaza B')
        t_d = services.solicitar_traslado(self.producto, self.bogota, self.matriz, 6, self.bodega_bogota)
        services.confirmar_recepcion(t_d, self.dueno, self.matriz)
        self.assert_conservado('Bogotá → principal confirmado')
        self.assertEqual((self.stock(self.matriz), self.stock(self.bogota), self.stock(self.cali)), (26, 4, 0))

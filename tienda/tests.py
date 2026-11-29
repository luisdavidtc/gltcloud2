"""
Pruebas del módulo Tienda Online.

Ejecutar:  python manage.py test tienda

Cubren: activación por el Superadministrador, menú y bloqueo según el módulo,
visibilidad de productos, aislamiento entre empresas, reserva de stock sin
sobreventa, idempotencia, cancelación, y registro de la venta sin doble
descuento ni duplicados.
"""

from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core import mail
from django.test import TestCase, override_settings
from django.urls import reverse

from cashregister.denominations import DENOMINACIONES
from cashregister.models import CashSession
from company import tesoreria
from company.models import Company
from inventory.models import Category, Product, ProductoEmpresa
from platform_admin.models import EmpresaModulo, Modulo
from sales.models import Sale
from tenants.models import Empresa
from tienda import services
from tienda.models import PedidoOnline, TiendaConfig

CustomUser = get_user_model()


def arqueo(**valores):
    return {str(d): valores.get(str(d), 0) for d in DENOMINACIONES}


class TiendaBase(TestCase):

    def setUp(self):
        self.modulo, _ = Modulo.objects.get_or_create(
            codigo='tienda_online', defaults={'nombre': 'Tienda Online', 'icono': 'bi-shop-window'},
        )
        self.a = Empresa.objects.create(nombre_comercial='Tienda A', nit='900000001-1', estado='activa')
        self.b = Empresa.objects.create(nombre_comercial='Tienda B', nit='900000002-1', estado='activa')
        for e in (self.a, self.b):
            EmpresaModulo.objects.update_or_create(empresa=e, modulo=self.modulo, defaults={'activo': True})
            for codigo in ('inventario', 'ventas', 'caja'):
                otro, _ = Modulo.objects.get_or_create(codigo=codigo, defaults={'nombre': codigo.title()})
                EmpresaModulo.objects.update_or_create(empresa=e, modulo=otro, defaults={'activo': True})
            TiendaConfig.objects.create(empresa=e, publicada=True, permite_recogida=True, permite_envio=True)

        self.admin_a = CustomUser.objects.create_user(
            username='admin_a', password='x', role='admin', empresa=self.a, email='a@a.com')
        self.admin_b = CustomUser.objects.create_user(
            username='admin_b', password='x', role='admin', empresa=self.b, email='b@b.com')
        self.super = CustomUser.objects.create_superuser(username='root', password='x', email='r@r.com')

        self.pa_visible = self._producto(self.a, 'Celular A', 'A-1', stock=3, precio='100000', visible=True)
        self.pa_oculto = self._producto(self.a, 'Oculto A', 'A-2', stock=5, precio='50000', visible=False)
        self.pb_visible = self._producto(self.b, 'Celular B', 'B-1', stock=4, precio='70000', visible=True)

    def _producto(self, empresa, nombre, codigo, stock, precio, visible):
        cat, _ = Category.obtener_o_crear(empresa, 'General')
        prod = Product.objects.create(empresa=empresa, nombre=nombre, categoria=cat, codigo=codigo)
        pe = prod.para_empresa(empresa)
        pe.stock, pe.precio_venta, pe.precio_compra = stock, Decimal(precio), Decimal('1000')
        pe.visible_en_tienda = visible
        pe.save()
        return pe

    def entrar(self, usuario, empresa):
        self.client.force_login(usuario)
        s = self.client.session
        s['empresa_activa_id'] = empresa.pk
        s.save()

    def datos(self, **extra):
        base = {
            'cliente_nombre': 'Juan Pérez', 'cliente_telefono': '3001234567',
            'tipo_entrega': 'recogida',
        }
        base.update(extra)
        return base

    def stock(self, pe):
        return ProductoEmpresa.objects.get(pk=pe.pk).stock


class DomiciliosBase(TiendaBase):
    def setUp(self):
        super().setUp()
        modulo, _ = Modulo.objects.get_or_create(
            codigo='domicilios_glt', defaults={'nombre': 'Domicilios GLT'},
        )
        for empresa in (self.a, self.b):
            EmpresaModulo.objects.create(empresa=empresa, modulo=modulo, activo=True)


class ActivacionYMenuTests(TiendaBase):

    def test_superadmin_controla_domicilios_independientemente(self):
        domicilios, _ = Modulo.objects.get_or_create(
            codigo='domicilios_glt', defaults={'nombre': 'Domicilios GLT'},
        )
        modulos = reverse('platform_admin:empresa_modulos', args=[self.a.pk])
        panel = reverse('tienda:domicilios_panel')
        tienda = reverse('tienda:resumen')
        self.entrar(self.admin_a, self.a)
        self.assertNotContains(self.client.get(reverse('dashboard:index')), panel)
        self.assertEqual(self.client.get(panel).status_code, 403)

        self.client.force_login(self.super)
        self.assertContains(self.client.get(modulos), 'Domicilios GLT')
        self.client.post(modulos, {'modulos': [domicilios.pk]})
        self.entrar(self.admin_a, self.a)
        self.assertContains(self.client.get(panel), panel)
        self.assertNotContains(self.client.get(panel), f'href="{tienda}"')
        self.assertEqual(self.client.get(tienda).status_code, 403)
        self.assertFalse(EmpresaModulo.objects.filter(empresa=self.b, modulo=domicilios, activo=True).exists())

        self.client.force_login(self.super)
        self.client.post(modulos, {'modulos': [self.modulo.pk]})
        self.entrar(self.admin_a, self.a)
        self.assertEqual(self.client.get(panel).status_code, 403)
        self.assertEqual(self.client.get(tienda).status_code, 200)


    def test_superadmin_activa_y_desactiva_sin_borrar_datos(self):
        EmpresaModulo.objects.filter(empresa=self.a, modulo=self.modulo).update(activo=False)
        self.client.force_login(self.super)
        url = reverse('platform_admin:empresa_modulos', args=[self.a.pk])

        self.client.post(url, {'modulos': [self.modulo.pk]})
        self.assertTrue(EmpresaModulo.objects.get(empresa=self.a, modulo=self.modulo).activo)

        pedido, _ = services.crear_pedido(self.a, {self.pa_visible.producto_id: 1}, self.datos())
        self.client.post(url, {})  # ningún módulo seleccionado => se apagan
        self.assertFalse(EmpresaModulo.objects.get(empresa=self.a, modulo=self.modulo).activo)
        # Nada se borró: pedido, configuración y visibilidad siguen ahí.
        self.assertTrue(PedidoOnline.objects.filter(pk=pedido.pk).exists())
        self.assertTrue(TiendaConfig.objects.filter(empresa=self.a).exists())
        self.assertTrue(ProductoEmpresa.objects.get(pk=self.pa_visible.pk).visible_en_tienda)
        # La otra empresa no se vio afectada.
        self.assertTrue(EmpresaModulo.objects.get(empresa=self.b, modulo=self.modulo).activo)

    def test_menu_aparece_y_desaparece_y_el_acceso_se_bloquea(self):
        self.entrar(self.admin_a, self.a)
        url_panel = reverse('tienda:resumen')
        resp = self.client.get(reverse('dashboard:index'))
        self.assertContains(resp, url_panel)
        self.assertEqual(self.client.get(url_panel).status_code, 200)

        EmpresaModulo.objects.filter(empresa=self.a, modulo=self.modulo).update(activo=False)
        resp = self.client.get(reverse('dashboard:index'))
        self.assertNotContains(resp, url_panel)
        self.assertEqual(self.client.get(url_panel).status_code, 403)
        self.assertEqual(self.client.get(reverse('tienda:pedidos')).status_code, 403)

    def test_modulo_apagado_cierra_la_tienda_publica(self):
        url = reverse('tienda_publica:catalogo', args=[self.a.slug])
        self.assertEqual(self.client.get(url).status_code, 200)
        EmpresaModulo.objects.filter(empresa=self.a, modulo=self.modulo).update(activo=False)
        self.assertEqual(self.client.get(url).status_code, 404)

    def test_tienda_no_publicada_o_empresa_suspendida_da_404(self):
        url = reverse('tienda_publica:catalogo', args=[self.a.slug])
        TiendaConfig.objects.filter(empresa=self.a).update(publicada=False)
        self.assertEqual(self.client.get(url).status_code, 404)
        TiendaConfig.objects.filter(empresa=self.a).update(publicada=True)
        Empresa.objects.filter(pk=self.a.pk).update(estado='suspendida')
        self.assertEqual(self.client.get(url).status_code, 404)

    def test_seed_modulos_no_activa_tienda_automaticamente(self):
        from django.core.management import call_command
        EmpresaModulo.objects.filter(modulo=self.modulo).delete()
        call_command('seed_modulos', '--activar-en-empresas', verbosity=0)
        self.assertFalse(EmpresaModulo.objects.filter(modulo=self.modulo).exists())


class VisibilidadProductoTests(TiendaBase):

    def test_productos_agotados_no_aparecen_con_configuracion_anterior(self):
        TiendaConfig.objects.filter(empresa=self.a).update(mostrar_agotados=True)
        ProductoEmpresa.objects.filter(pk=self.pa_visible.pk).update(stock=0)
        catalogo = reverse('tienda_publica:catalogo', args=[self.a.slug])
        detalle = reverse('tienda_publica:producto', args=[self.a.slug, self.pa_visible.producto_id])
        self.assertNotContains(self.client.get(catalogo), self.pa_visible.producto.nombre)
        self.assertEqual(self.client.get(detalle).status_code, 404)

    def test_filtro_catalogo_por_categoria_y_busqueda(self):
        categoria = Category.objects.create(empresa=self.a, nombre='Accesorios')
        producto = self.pa_oculto.producto
        producto.categoria = categoria
        producto.save(update_fields=['categoria'])
        self.entrar(self.admin_a, self.a)
        url = reverse('tienda:catalogo')
        respuesta = self.client.get(url, {'categoria': categoria.pk, 'q': 'Oculto', 'filtro': 'ocultos'})
        self.assertContains(respuesta, producto.nombre)
        self.assertNotContains(respuesta, self.pa_visible.producto.nombre)


    def _post_producto(self, pe, **extra):
        p = pe.producto
        datos = {
            'nombre': p.nombre, 'categoria': p.categoria_id, 'codigo': p.codigo,
            'tipo_iva_compra': 'gravado', 'impuesto_compra_porcentaje': '19',
            'aplica_impoconsumo_compra': 'False', 'impoconsumo_compra_porcentaje': '8',
            'tipo_iva_venta': 'gravado', 'impuesto_venta_porcentaje': '19',
            'stock': str(pe.stock), 'stock_minimo': '0',
            'precio_compra': '1000', 'precio_venta': str(pe.precio_venta),
        }
        datos.update(extra)
        return self.client.post(reverse('inventory:product_update', args=[p.pk]), datos)

    def test_editar_producto_activa_y_desactiva_visibilidad(self):
        self.entrar(self.admin_a, self.a)
        self._post_producto(self.pa_oculto, visible_en_tienda='on')
        self.assertTrue(ProductoEmpresa.objects.get(pk=self.pa_oculto.pk).visible_en_tienda)
        self._post_producto(self.pa_oculto)  # sin el campo => apagado
        self.assertFalse(ProductoEmpresa.objects.get(pk=self.pa_oculto.pk).visible_en_tienda)

    def test_con_modulo_apagado_editar_producto_no_borra_la_visibilidad(self):
        EmpresaModulo.objects.filter(empresa=self.a, modulo=self.modulo).update(activo=False)
        self.entrar(self.admin_a, self.a)
        self._post_producto(self.pa_visible)
        self.assertTrue(ProductoEmpresa.objects.get(pk=self.pa_visible.pk).visible_en_tienda)

    def test_catalogo_publico_solo_muestra_visibles_de_su_empresa(self):
        resp = self.client.get(reverse('tienda_publica:catalogo', args=[self.a.slug]))
        self.assertContains(resp, 'Celular A')
        self.assertNotContains(resp, 'Oculto A')
        self.assertNotContains(resp, 'Celular B')
        # El detalle de un producto oculto o de otra empresa no existe.
        self.assertEqual(self.client.get(
            reverse('tienda_publica:producto', args=[self.a.slug, self.pa_oculto.producto_id])).status_code, 404)
        self.assertEqual(self.client.get(
            reverse('tienda_publica:producto', args=[self.a.slug, self.pb_visible.producto_id])).status_code, 404)

    def test_requisitos_de_publicacion(self):
        sin_precio = self._producto(self.a, 'Sin precio', 'A-3', stock=2, precio='0', visible=True)
        agotado = self._producto(self.a, 'Agotado', 'A-4', stock=0, precio='9000', visible=True)
        resp = self.client.get(reverse('tienda_publica:catalogo', args=[self.a.slug]))
        self.assertNotContains(resp, 'Sin precio')
        self.assertNotContains(resp, 'Agotado')
        self.assertTrue(services.razones_no_publicable(sin_precio))
        self.assertTrue(services.razones_no_publicable(agotado))

    def test_el_panel_no_puede_cambiar_visibilidad_de_otra_empresa(self):
        self.entrar(self.admin_b, self.b)
        resp = self.client.post(reverse('tienda:catalogo_visibilidad', args=[self.pa_visible.pk]))
        self.assertEqual(resp.status_code, 404)
        self.assertTrue(ProductoEmpresa.objects.get(pk=self.pa_visible.pk).visible_en_tienda)

    def test_producto_oculto_sigue_funcionando_en_el_inventario(self):
        self.entrar(self.admin_a, self.a)
        resp = self.client.get(reverse('inventory:product_list'))
        self.assertContains(resp, 'Oculto A')


class PedidosEInventarioTests(TiendaBase):

    def test_pedido_reserva_stock_y_no_permite_sobreventa(self):
        pid = self.pa_visible.producto_id
        pedido, creado = services.crear_pedido(self.a, {pid: 2}, self.datos())
        self.assertTrue(creado)
        self.assertEqual(self.stock(self.pa_visible), 1)
        self.assertEqual(pedido.total, Decimal('200000.00'))
        self.assertTrue(pedido.stock_reservado)
        with self.assertRaises(services.TiendaError):
            services.crear_pedido(self.a, {pid: 2}, self.datos())
        self.assertEqual(self.stock(self.pa_visible), 1)
        self.assertEqual(PedidoOnline.objects.filter(empresa=self.a).count(), 1)

    def test_el_precio_lo_define_el_servidor(self):
        pedido, _ = services.crear_pedido(self.a, {self.pa_visible.producto_id: 1}, self.datos(precio='1'))
        self.assertEqual(pedido.items.get().precio_unitario, Decimal('100000.00'))

    def test_no_se_puede_pedir_producto_oculto_ni_de_otra_empresa(self):
        for pe in (self.pa_oculto, self.pb_visible):
            with self.assertRaises(services.TiendaError):
                services.crear_pedido(self.a, {pe.producto_id: 1}, self.datos())
        self.assertEqual(self.stock(self.pa_oculto), 5)
        self.assertEqual(self.stock(self.pb_visible), 4)

    def test_un_error_en_una_linea_revierte_todo(self):
        otro = self._producto(self.a, 'Otro', 'A-9', stock=1, precio='5000', visible=True)
        with self.assertRaises(services.TiendaError):
            services.crear_pedido(self.a, {self.pa_visible.producto_id: 1, otro.producto_id: 5}, self.datos())
        self.assertEqual(self.stock(self.pa_visible), 3)
        self.assertEqual(PedidoOnline.objects.count(), 0)

    def test_reenvio_del_formulario_no_duplica_pedido_ni_descuento(self):
        pid = self.pa_visible.producto_id
        p1, c1 = services.crear_pedido(self.a, {pid: 1}, self.datos(), clave='abc123')
        p2, c2 = services.crear_pedido(self.a, {pid: 1}, self.datos(), clave='abc123')
        self.assertTrue(c1)
        self.assertFalse(c2)
        self.assertEqual(p1.pk, p2.pk)
        self.assertEqual(self.stock(self.pa_visible), 2)

    def test_consecutivo_por_empresa(self):
        p1, _ = services.crear_pedido(self.a, {self.pa_visible.producto_id: 1}, self.datos())
        p2, _ = services.crear_pedido(self.b, {self.pb_visible.producto_id: 1}, self.datos())
        p3, _ = services.crear_pedido(self.a, {self.pa_visible.producto_id: 1}, self.datos())
        self.assertEqual((p1.numero, p2.numero, p3.numero), (1, 1, 2))

    def test_cancelar_devuelve_stock_una_sola_vez(self):
        pedido, _ = services.crear_pedido(self.a, {self.pa_visible.producto_id: 2}, self.datos())
        services.cambiar_estado(pedido.pk, self.a, 'cancelado', self.admin_a)
        self.assertEqual(self.stock(self.pa_visible), 3)
        with self.assertRaises(services.TiendaError):
            services.cambiar_estado(pedido.pk, self.a, 'cancelado', self.admin_a)
        self.assertEqual(self.stock(self.pa_visible), 3)

    def test_transiciones_invalidas(self):
        pedido, _ = services.crear_pedido(self.a, {self.pa_visible.producto_id: 1}, self.datos())
        with self.assertRaises(services.TiendaError):
            services.cambiar_estado(pedido.pk, self.a, 'entregado', self.admin_a)
        with self.assertRaises(services.TiendaError):  # recogida no se "envía"
            for estado in ('confirmado', 'en_preparacion', 'listo', 'enviado'):
                services.cambiar_estado(pedido.pk, self.a, estado, self.admin_a)

    def test_envio_exige_direccion_en_el_checkout_publico(self):
        url_add = reverse('tienda_publica:carrito_agregar', args=[self.a.slug, self.pa_visible.producto_id])
        self.client.post(url_add, {'cantidad': 1})
        url = reverse('tienda_publica:checkout', args=[self.a.slug])
        resp = self.client.post(url, self.datos(tipo_entrega='envio'))
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(PedidoOnline.objects.count(), 0)
        self.assertEqual(self.stock(self.pa_visible), 3)

    def test_flujo_publico_completo(self):
        self.client.post(reverse('tienda_publica:carrito_agregar', args=[self.a.slug, self.pa_visible.producto_id]),
                         {'cantidad': 2})
        resp = self.client.post(
            reverse('tienda_publica:checkout', args=[self.a.slug]), self.datos(clave='k1'))
        pedido = PedidoOnline.objects.get()
        self.assertRedirects(resp, reverse('tienda_publica:pedido', args=[self.a.slug, pedido.token]))
        self.assertEqual(self.stock(self.pa_visible), 1)
        # El seguimiento solo funciona con el token y dentro de la empresa correcta.
        self.assertEqual(self.client.get(reverse('tienda_publica:pedido', args=[self.a.slug, pedido.token])).status_code, 200)
        self.assertEqual(self.client.get(reverse('tienda_publica:pedido', args=[self.b.slug, pedido.token])).status_code, 404)

    def test_aislamiento_de_pedidos_en_el_panel(self):
        pedido, _ = services.crear_pedido(self.a, {self.pa_visible.producto_id: 1}, self.datos())
        self.entrar(self.admin_b, self.b)
        self.assertEqual(self.client.get(reverse('tienda:pedido_detalle', args=[pedido.pk])).status_code, 404)
        self.assertEqual(self.client.post(reverse('tienda:pedido_estado', args=[pedido.pk]), {'estado': 'confirmado'}).status_code, 404)
        self.assertNotContains(self.client.get(reverse('tienda:pedidos')), 'Juan Pérez')
        pedido.refresh_from_db()
        self.assertEqual(pedido.estado, 'pendiente')
        with self.assertRaises(PedidoOnline.DoesNotExist):
            services.cambiar_estado(pedido.pk, self.b, 'confirmado', self.admin_b)

    def test_panel_de_la_empresa_ve_su_pedido_y_cambia_estado(self):
        pedido, _ = services.crear_pedido(self.a, {self.pa_visible.producto_id: 1}, self.datos())
        self.entrar(self.admin_a, self.a)
        self.assertContains(self.client.get(reverse('tienda:pedido_detalle', args=[pedido.pk])), 'Juan Pérez')
        self.client.post(reverse('tienda:pedido_estado', args=[pedido.pk]), {'estado': 'confirmado'})
        pedido.refresh_from_db()
        self.assertEqual(pedido.estado, 'confirmado')
        self.assertEqual(pedido.eventos.count(), 2)


class VentaDesdePedidoTests(TiendaBase):

    def setUp(self):
        super().setUp()
        self.company = Company.para_empresa(self.a)
        tesoreria.asegurar_metodos_tesoreria(self.company)
        self.efectivo = self.company.metodos_pago.create(nombre='Efectivo', codigo='efectivo', afecta_caja=True)
        self.sesion = CashSession.objects.create(
            empresa=self.a, usuario=self.admin_a, saldo_inicial=0,
            apertura_denominaciones=arqueo(**{'100000': 1}),
        )

    def _entregado(self, cantidad=2):
        pedido, _ = services.crear_pedido(self.a, {self.pa_visible.producto_id: cantidad}, self.datos(cliente_documento='123456'))
        for estado in ('confirmado', 'en_preparacion', 'listo', 'entregado'):
            services.cambiar_estado(pedido.pk, self.a, estado, self.admin_a)
        return pedido

    def test_registrar_venta_no_descuenta_stock_otra_vez_y_no_se_duplica(self):
        pedido = self._entregado(2)
        self.assertEqual(self.stock(self.pa_visible), 1)
        ventas_antes = Sale.objects.count()

        venta = services.facturar_pedido(pedido.pk, self.a, self.admin_a, self.efectivo.pk)
        self.assertEqual(self.stock(self.pa_visible), 1)  # sin doble descuento
        self.assertEqual(venta.total, Decimal('200000.00'))
        self.assertEqual(venta.items.count(), 1)
        self.assertEqual(Sale.objects.count(), ventas_antes + 1)
        pedido.refresh_from_db()
        self.assertEqual(pedido.venta_id, venta.pk)

        with self.assertRaises(services.TiendaError):
            services.facturar_pedido(pedido.pk, self.a, self.admin_a, self.efectivo.pk)
        self.assertEqual(Sale.objects.count(), ventas_antes + 1)

    def test_no_se_puede_cancelar_un_pedido_con_venta(self):
        pedido = self._entregado(1)
        services.facturar_pedido(pedido.pk, self.a, self.admin_a, self.efectivo.pk)
        with self.assertRaises(services.TiendaError):
            services.cambiar_estado(pedido.pk, self.a, 'cancelado', self.admin_a)

    def test_solo_pedidos_entregados_y_con_caja_abierta(self):
        pedido, _ = services.crear_pedido(self.a, {self.pa_visible.producto_id: 1}, self.datos())
        with self.assertRaises(services.TiendaError):
            services.facturar_pedido(pedido.pk, self.a, self.admin_a, self.efectivo.pk)
        entregado = self._entregado(1)
        CashSession.objects.filter(pk=self.sesion.pk).update(estado=CashSession.Estado.CERRADA)
        with self.assertRaises(services.TiendaError):
            services.facturar_pedido(entregado.pk, self.a, self.admin_a, self.efectivo.pk)
        self.assertFalse(Sale.objects.filter(observaciones__contains=entregado.numero_display).exists())

    def test_anular_la_venta_con_el_flujo_existente_devuelve_el_stock(self):
        pedido = self._entregado(2)
        venta = services.facturar_pedido(pedido.pk, self.a, self.admin_a, self.efectivo.pk)
        self.entrar(self.admin_a, self.a)
        self.client.post(reverse('sales:sale_void', args=[venta.pk]), {'motivo': 'Anulación de prueba', 'confirmar': 'on'})
        self.assertEqual(self.stock(self.pa_visible), 3)


@override_settings(
    EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend',
    TIENDA_ADMIN_BASE_URL='https://erp.example.test',
)
class AvisoPedidoTests(TiendaBase):
    def test_correo_despues_del_commit_y_sin_duplicados(self):
        self.a.email = 'empresa@example.test'
        TiendaConfig.objects.filter(empresa=self.a).update(email_contacto='tienda@example.test')
        lineas = {self.pa_visible.producto_id: 2}

        with self.captureOnCommitCallbacks(execute=True) as pendientes:
            pedido, creado = services.crear_pedido(self.a, lineas, self.datos(), clave='aviso')
            self.assertTrue(creado)
            self.assertEqual(mail.outbox, [])
            repetido, creado = services.crear_pedido(self.a, lineas, self.datos(), clave='aviso')
            self.assertEqual(repetido.pk, pedido.pk)
            self.assertFalse(creado)

        self.assertEqual(len(pendientes), 1)
        aviso, = mail.outbox
        self.assertEqual(aviso.to, ['tienda@example.test'])
        ruta = reverse('tienda:pedido_detalle', args=[pedido.pk])
        for dato in (pedido.numero_display, pedido.cliente_nombre, '200,000.00',
                     self.pa_visible.producto.nombre, f'https://erp.example.test{ruta}'):
            self.assertIn(dato, aviso.body)

    def test_error_de_correo_conserva_pedido_y_reserva(self):
        self.a.email = 'empresa@example.test'
        with patch('tienda.services.send_mail', side_effect=OSError('SMTP')) as envio:
            with self.assertLogs('tienda.services', level='ERROR'):
                with self.captureOnCommitCallbacks(execute=True):
                    pedido, creado = services.crear_pedido(
                        self.a, {self.pa_visible.producto_id: 1}, self.datos(),
                    )

        self.assertTrue(creado)
        self.assertEqual(envio.call_args.args[3], ['empresa@example.test'])
        self.assertTrue(PedidoOnline.objects.get(pk=pedido.pk).stock_reservado)
        self.assertEqual(self.stock(self.pa_visible), 2)

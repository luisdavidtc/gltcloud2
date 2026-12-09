"""
Pruebas del sistema de temas visuales de la tienda online.

Ejecutar:  python manage.py test tienda.tests_temas

Cubren: tema predeterminado, selección y persistencia por empresa, dos empresas
con temas distintos a la vez, aislamiento (banners, categorías, destacados), roles
y módulo apagado, vista previa de solo lectura, que cada tema muestre los datos
reales y siga permitiendo carrito/pedido sin sobreventa, y la migración de datos.
"""

import shutil
import tempfile
import uuid
from io import BytesIO

from django.apps import apps as django_apps
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, override_settings
from django.urls import reverse
from PIL import Image

from inventory.models import Category, ProductoEmpresa
from platform_admin.models import EmpresaModulo
from tienda import services, temas
from tienda.models import (
    PedidoOnline, TiendaBanner, TiendaCategoriaDestacada, TiendaConfig, TiendaProductoDestacado,
)
from tienda.tests import TiendaBase

CustomUser = get_user_model()


def png(ancho=40, alto=20, color=(200, 30, 30)):
    buf = BytesIO()
    Image.new('RGB', (ancho, alto), color).save(buf, 'PNG')
    return SimpleUploadedFile('banner.png', buf.getvalue(), content_type='image/png')


class TemasBase(TiendaBase):

    def setUp(self):
        super().setUp()
        self.media = tempfile.mkdtemp()
        sobre = override_settings(MEDIA_ROOT=self.media)
        sobre.enable()
        self.addCleanup(sobre.disable)
        self.addCleanup(shutil.rmtree, self.media, True)

    def publica(self, empresa, nombre='catalogo', *args):
        return reverse(f'tienda_publica:{nombre}', args=[empresa.slug, *args])

    def elegir_tema(self, usuario, empresa, codigo):
        self.entrar(usuario, empresa)
        return self.client.post(reverse('tienda:diseno'), {'seccion': 'tema', 'tema': codigo})

    def tema_de(self, empresa):
        return TiendaConfig.objects.get(empresa=empresa).tema


class SeleccionDeTemaTests(TemasBase):

    def test_la_tienda_abre_con_el_tema_predeterminado(self):
        resp = Client().get(self.publica(self.a))
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(self.tema_de(self.a), temas.TEMA_PREDETERMINADO)
        self.assertContains(resp, 'tema-comercial')

    def test_una_empresa_selecciona_y_guarda_otro_tema_y_persiste(self):
        resp = self.elegir_tema(self.admin_a, self.a, 'industrial')
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(self.tema_de(self.a), 'industrial')
        # Un navegador nuevo (otra sesión) ve el tema guardado.
        nuevo = Client().get(self.publica(self.a))
        self.assertContains(nuevo, 'tema-industrial')
        self.assertNotContains(nuevo, 'tema-comercial')

    def test_dos_empresas_usan_temas_distintos_a_la_vez(self):
        self.elegir_tema(self.admin_a, self.a, 'minimalista')
        self.elegir_tema(self.admin_b, self.b, 'lifestyle')
        self.assertContains(Client().get(self.publica(self.a)), 'tema-minimalista')
        self.assertContains(Client().get(self.publica(self.b)), 'tema-lifestyle')

    def test_cambiar_el_tema_de_una_empresa_no_toca_la_otra(self):
        self.elegir_tema(self.admin_b, self.b, 'industrial')
        self.elegir_tema(self.admin_a, self.a, 'lifestyle')
        self.assertEqual(self.tema_de(self.b), 'industrial')
        self.assertContains(Client().get(self.publica(self.b)), 'tema-industrial')

    def test_codigo_de_tema_invalido_se_rechaza(self):
        self.elegir_tema(self.admin_a, self.a, 'no-existe')
        self.assertEqual(self.tema_de(self.a), 'comercial')

    def test_un_valor_guardado_invalido_cae_al_predeterminado(self):
        TiendaConfig.objects.filter(empresa=self.a).update(tema='borrado')
        resp = Client().get(self.publica(self.a))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'tema-comercial')

    def test_el_cambio_de_tema_no_altera_productos_precios_ni_stock(self):
        antes = list(ProductoEmpresa.objects.values_list('pk', 'stock', 'precio_venta', 'visible_en_tienda'))
        for codigo in temas.TEMAS:
            self.elegir_tema(self.admin_a, self.a, codigo)
        self.assertEqual(
            list(ProductoEmpresa.objects.values_list('pk', 'stock', 'precio_venta', 'visible_en_tienda')), antes)
        self.assertEqual(PedidoOnline.objects.count(), 0)


class PermisosTests(TemasBase):

    def test_un_vendedor_no_puede_cambiar_el_tema(self):
        vendedor = CustomUser.objects.create_user(
            username='vend_a', password='x', role='vendedor', empresa=self.a, email='v@a.com')
        self.entrar(vendedor, self.a)
        inicio = reverse('dashboard:index')
        respuesta = self.client.post(reverse('tienda:diseno'), {'seccion': 'tema', 'tema': 'industrial'})
        self.assertRedirects(respuesta, inicio, fetch_redirect_response=False)
        respuesta = self.client.get(reverse('tienda:diseno_previa', args=['industrial']))
        self.assertRedirects(respuesta, inicio, fetch_redirect_response=False)
        self.assertEqual(self.tema_de(self.a), 'comercial')

    def test_sin_sesion_no_se_puede_configurar(self):
        resp = Client().post(reverse('tienda:diseno'), {'seccion': 'tema', 'tema': 'industrial'})
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(self.tema_de(self.a), 'comercial')

    def test_con_el_modulo_apagado_el_panel_de_diseno_se_bloquea_y_la_tienda_cierra(self):
        self.entrar(self.admin_a, self.a)
        EmpresaModulo.objects.filter(empresa=self.a, modulo=self.modulo).update(activo=False)
        self.assertEqual(self.client.get(reverse('tienda:diseno')).status_code, 403)
        self.assertEqual(self.client.post(reverse('tienda:diseno'), {'seccion': 'tema', 'tema': 'lifestyle'}).status_code, 403)
        self.assertEqual(self.client.get(reverse('tienda:diseno_previa', args=['lifestyle'])).status_code, 403)
        self.assertEqual(Client().get(self.publica(self.a)).status_code, 404)
        self.assertEqual(self.tema_de(self.a), 'comercial')

    def test_la_empresa_no_puede_forzar_la_configuracion_de_otra(self):
        # Aunque envíe el id de la empresa B en el POST, solo se guarda en la propia.
        self.entrar(self.admin_a, self.a)
        self.client.post(reverse('tienda:diseno'), {
            'seccion': 'tema', 'tema': 'lifestyle', 'empresa': self.b.pk, 'id': TiendaConfig.objects.get(empresa=self.b).pk})
        self.assertEqual(self.tema_de(self.a), 'lifestyle')
        self.assertEqual(self.tema_de(self.b), 'comercial')


class CadaTemaTests(TemasBase):

    def test_todos_los_temas_muestran_datos_reales_de_los_servicios(self):
        for codigo in temas.TEMAS:
            with self.subTest(tema=codigo):
                TiendaConfig.objects.filter(empresa=self.a).update(tema=codigo)
                for url in (self.publica(self.a), self.publica(self.a) + '?ver=catalogo',
                            self.publica(self.a) + '?q=Celular',
                            self.publica(self.a, 'producto', self.pa_visible.producto_id),
                            self.publica(self.a, 'carrito')):
                    resp = Client().get(url)
                    self.assertEqual(resp.status_code, 200, url)
                    self.assertContains(resp, f'tema-{codigo}')
                resp = Client().get(self.publica(self.a))
                self.assertContains(resp, 'Celular A')
                self.assertContains(resp, '100000')
                self.assertNotContains(resp, 'Oculto A')      # producto no visible
                self.assertNotContains(resp, 'Celular B')     # producto de otra empresa

    def test_carrito_y_pedido_funcionan_con_cada_tema_y_no_hay_sobreventa(self):
        for codigo in temas.TEMAS:
            with self.subTest(tema=codigo):
                TiendaConfig.objects.filter(empresa=self.a).update(tema=codigo)
                ProductoEmpresa.objects.filter(pk=self.pa_visible.pk).update(stock=3)
                cliente = Client()
                # Pide más de lo que hay: se limita a la existencia.
                cliente.post(self.publica(self.a, 'carrito_agregar', self.pa_visible.producto_id), {'cantidad': 50})
                resp = cliente.get(self.publica(self.a, 'carrito'))
                self.assertEqual(resp.context['lineas'][0]['cantidad'], 3)
                n_antes = PedidoOnline.objects.count()
                resp = cliente.post(self.publica(self.a, 'checkout'), self.datos(clave=uuid.uuid4().hex))
                self.assertEqual(resp.status_code, 302)
                self.assertEqual(PedidoOnline.objects.count(), n_antes + 1)
                self.assertEqual(self.stock(self.pa_visible), 0)

    def test_el_estilo_usa_la_paleta_del_tema_o_la_de_la_empresa(self):
        TiendaConfig.objects.filter(empresa=self.a).update(
            tema='industrial', color_primario='#123456', color_secundario='#654321', usar_colores_del_tema=True)
        self.assertContains(Client().get(self.publica(self.a)), '--t-primario: #f2a900')
        TiendaConfig.objects.filter(empresa=self.a).update(usar_colores_del_tema=False)
        resp = Client().get(self.publica(self.a))
        self.assertContains(resp, '--t-primario: #123456')
        self.assertContains(resp, '--t-secundario: #654321')

    def test_los_colores_de_una_empresa_no_aparecen_en_la_otra(self):
        TiendaConfig.objects.filter(empresa=self.a).update(color_primario='#123456', usar_colores_del_tema=False)
        self.assertNotContains(Client().get(self.publica(self.b)), '#123456')

    def test_el_texto_sobre_el_color_tiene_contraste(self):
        self.assertEqual(temas.texto_sobre('#f2a900'), '#14181c')   # amarillo → texto oscuro
        self.assertEqual(temas.texto_sobre('#111111'), '#ffffff')   # negro → texto claro

    def test_destacados_novedades_y_categorias_salen_del_inventario(self):
        TiendaProductoDestacado.objects.create(empresa=self.a, producto_empresa=self.pa_visible)
        # Un destacado que ya no es publicable no aparece.
        TiendaProductoDestacado.objects.create(empresa=self.a, producto_empresa=self.pa_oculto, orden=1)
        resp = Client().get(self.publica(self.a))
        self.assertEqual([pe.pk for pe in resp.context['productos_destacados']], [self.pa_visible.pk])
        self.assertContains(resp, 'Productos destacados')
        self.assertNotContains(resp, 'Oculto A')
        self.assertEqual([c.nombre for c in resp.context['categorias_inicio']], ['GENERAL'])

    def test_los_bloques_se_pueden_ocultar(self):
        TiendaProductoDestacado.objects.create(empresa=self.a, producto_empresa=self.pa_visible)
        TiendaConfig.objects.filter(empresa=self.a).update(
            mostrar_destacados=False, mostrar_novedades=False, mostrar_categorias_inicio=False)
        resp = Client().get(self.publica(self.a))
        self.assertNotContains(resp, 'Productos destacados')
        self.assertNotContains(resp, 'Novedades')
        self.assertNotContains(resp, 'Compra por categoría')

    def test_la_portada_funciona_sin_banners_ni_personalizacion(self):
        resp = Client().get(self.publica(self.a))
        self.assertContains(resp, 'tv-hero-defecto')

    def test_el_listado_conserva_la_busqueda_y_la_paginacion(self):
        resp = Client().get(self.publica(self.a) + '?q=Celular')
        self.assertEqual([pe.producto.nombre for pe in resp.context['pagina']], ['Celular A'])
        self.assertTemplateUsed(resp, 'tienda/publica/catalogo.html')
        resp = Client().get(self.publica(self.a))
        self.assertTemplateUsed(resp, 'tienda/publica/inicio.html')


class BannersYCategoriasTests(TemasBase):

    def crear_banner(self, empresa=None, **extra):
        datos = {'posicion': 'principal', 'titulo': 'Oferta', 'orden': 0, 'activo': 'on', 'imagen': png()}
        datos.update(extra)
        return datos

    def test_crear_banner_lo_optimiza_y_se_muestra_en_el_inicio(self):
        self.entrar(self.admin_a, self.a)
        resp = self.client.post(reverse('tienda:banner_nuevo'), self.crear_banner(imagen=png(3000, 1000)))
        self.assertEqual(resp.status_code, 302)
        banner = TiendaBanner.objects.get(empresa=self.a)
        self.assertLessEqual(banner.imagen.width, 1920)
        self.assertContains(Client().get(self.publica(self.a)), banner.imagen.url)

    def test_los_banners_de_una_empresa_no_salen_en_la_otra(self):
        self.entrar(self.admin_a, self.a)
        self.client.post(reverse('tienda:banner_nuevo'), self.crear_banner(titulo='Solo de A'))
        self.assertContains(Client().get(self.publica(self.a)), 'Solo de A')
        self.assertNotContains(Client().get(self.publica(self.b)), 'Solo de A')

    def test_no_se_puede_editar_ni_eliminar_el_banner_de_otra_empresa(self):
        banner = TiendaBanner.objects.create(empresa=self.a, titulo='De A', imagen=png().name)
        self.entrar(self.admin_b, self.b)
        self.assertEqual(self.client.get(reverse('tienda:banner_editar', args=[banner.pk])).status_code, 404)
        self.assertEqual(self.client.post(reverse('tienda:banner_editar', args=[banner.pk]),
                                          self.crear_banner(titulo='Hackeado')).status_code, 404)
        self.assertEqual(self.client.post(reverse('tienda:banner_eliminar', args=[banner.pk])).status_code, 404)
        banner.refresh_from_db()
        self.assertEqual(banner.titulo, 'De A')

    def test_enlaces_peligrosos_se_rechazan(self):
        self.entrar(self.admin_a, self.a)
        for malo in ('javascript:alert(1)', '//evil.com/x', 'data:text/html,hola'):
            self.client.post(reverse('tienda:banner_nuevo'), self.crear_banner(enlace=malo))
        self.assertEqual(TiendaBanner.objects.count(), 0)
        self.client.post(reverse('tienda:banner_nuevo'), self.crear_banner(enlace='/tienda/a/?categoria=1'))
        self.client.post(reverse('tienda:banner_nuevo'), self.crear_banner(enlace='https://ejemplo.com/promo'))
        self.assertEqual(TiendaBanner.objects.count(), 2)

    def test_limite_de_banners_por_posicion(self):
        self.entrar(self.admin_a, self.a)
        for _ in range(services.MAX_BANNERS['promocional'] + 2):
            self.client.post(reverse('tienda:banner_nuevo'), self.crear_banner(posicion='promocional'))
        self.assertEqual(TiendaBanner.objects.filter(posicion='promocional').count(), services.MAX_BANNERS['promocional'])

    def test_un_archivo_que_no_es_imagen_se_rechaza(self):
        self.entrar(self.admin_a, self.a)
        falso = SimpleUploadedFile('x.png', b'no soy una imagen', content_type='image/png')
        self.client.post(reverse('tienda:banner_nuevo'), self.crear_banner(imagen=falso))
        self.assertEqual(TiendaBanner.objects.count(), 0)

    def test_categorias_destacadas_en_orden_y_solo_de_la_propia_empresa(self):
        otra = Category.objects.get(empresa=self.b, nombre='GENERAL')
        propia = Category.objects.get(empresa=self.a, nombre='GENERAL')
        self.entrar(self.admin_a, self.a)
        # Categoría de la empresa B → inválida, no se guarda nada.
        resp = self.client.post(reverse('tienda:diseno'), {'seccion': 'categorias', 'categorias': [str(otra.pk)]})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(TiendaCategoriaDestacada.objects.count(), 0)
        # Categoría propia → se guarda.
        resp = self.client.post(reverse('tienda:diseno'), {
            'seccion': 'categorias', 'categorias': [str(propia.pk)], f'orden_{propia.pk}': '2'})
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(list(TiendaCategoriaDestacada.objects.values_list('empresa_id', 'categoria_id')),
                         [(self.a.pk, propia.pk)])

    def test_destacar_producto_solo_de_la_propia_empresa(self):
        self.entrar(self.admin_a, self.a)
        self.assertEqual(self.client.post(reverse('tienda:destacar_producto', args=[self.pb_visible.pk])).status_code, 404)
        self.assertEqual(TiendaProductoDestacado.objects.count(), 0)
        self.client.post(reverse('tienda:destacar_producto', args=[self.pa_visible.pk]))
        self.assertEqual(TiendaProductoDestacado.objects.filter(empresa=self.a).count(), 1)
        self.client.post(reverse('tienda:destacar_producto', args=[self.pa_visible.pk]))   # alterna
        self.assertEqual(TiendaProductoDestacado.objects.count(), 0)

    def test_restaurar_vuelve_a_los_valores_del_tema_sin_borrar_contenido(self):
        TiendaBanner.objects.create(empresa=self.a, titulo='Se queda', imagen=png().name)
        TiendaConfig.objects.filter(empresa=self.a).update(
            usar_colores_del_tema=False, tipografia='clasica', mostrar_novedades=False,
            nombre_comercial='Mi marca', mensaje_promocional='Promo', publicada=True)
        self.entrar(self.admin_a, self.a)
        self.assertEqual(self.client.post(reverse('tienda:diseno_restaurar')).status_code, 302)
        config = TiendaConfig.objects.get(empresa=self.a)
        self.assertTrue(config.usar_colores_del_tema)
        self.assertEqual(config.tipografia, 'tema')
        self.assertTrue(config.mostrar_novedades)
        self.assertEqual((config.nombre_comercial, config.mensaje_promocional, config.publicada), ('Mi marca', 'Promo', True))
        self.assertEqual(TiendaBanner.objects.filter(empresa=self.a).count(), 1)

    def test_secciones_de_diseno_cargan_y_guardan(self):
        self.entrar(self.admin_a, self.a)
        for seccion in ('tema', 'identidad', 'inicio', 'banners', 'categorias', 'contacto'):
            self.assertEqual(self.client.get(reverse('tienda:diseno') + f'?seccion={seccion}').status_code, 200, seccion)
        resp = self.client.post(reverse('tienda:diseno'), {
            'seccion': 'contacto', 'telefono_contacto': '3001112233', 'whatsapp_contacto': '573001112233',
            'instagram_url': 'https://instagram.com/mitienda'})
        self.assertEqual(resp.status_code, 302)
        self.assertContains(Client().get(self.publica(self.a)), 'https://instagram.com/mitienda')
        self.assertContains(Client().get(self.publica(self.a)), 'https://wa.me/573001112233')
        self.assertNotContains(Client().get(self.publica(self.b)), 'instagram.com/mitienda')


class VistaPreviaTests(TemasBase):

    def test_la_vista_previa_no_crea_pedidos_ni_cambia_stock_ni_tema(self):
        self.entrar(self.admin_a, self.a)
        for codigo in temas.TEMAS:
            for vista in ('inicio', 'catalogo'):
                resp = self.client.get(reverse('tienda:diseno_previa', args=[codigo]) + f'?vista={vista}')
                self.assertEqual(resp.status_code, 200)
                self.assertContains(resp, f'tema-{codigo}')
                self.assertContains(resp, 'Solo lectura')
                self.assertContains(resp, 'inert')
        self.assertEqual(PedidoOnline.objects.count(), 0)
        self.assertEqual(self.stock(self.pa_visible), 3)
        self.assertEqual(self.tema_de(self.a), 'comercial')

    def test_la_vista_previa_no_acepta_escrituras(self):
        self.entrar(self.admin_a, self.a)
        resp = self.client.post(reverse('tienda:diseno_previa', args=['industrial']), {'tema': 'industrial'})
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(self.tema_de(self.a), 'comercial')

    def test_vista_previa_de_tema_inexistente_da_404(self):
        self.entrar(self.admin_a, self.a)
        self.assertEqual(self.client.get(reverse('tienda:diseno_previa', args=['zzz'])).status_code, 404)

    def test_la_vista_previa_funciona_aunque_la_tienda_este_cerrada(self):
        TiendaConfig.objects.filter(empresa=self.a).update(publicada=False)
        self.entrar(self.admin_a, self.a)
        self.assertEqual(self.client.get(reverse('tienda:diseno_previa', args=['lifestyle'])).status_code, 200)

    def test_sin_productos_publicados_usa_ejemplos_rotulados_solo_en_la_previa(self):
        ProductoEmpresa.objects.filter(empresa=self.a).update(visible_en_tienda=False)
        self.entrar(self.admin_a, self.a)
        resp = self.client.get(reverse('tienda:diseno_previa', args=['comercial']))
        self.assertContains(resp, 'Producto de ejemplo 1')
        self.assertContains(resp, 'productos de ejemplo')
        publico = Client().get(self.publica(self.a))
        self.assertNotContains(publico, 'Producto de ejemplo')

    def test_la_previa_usa_la_empresa_del_usuario(self):
        self.entrar(self.admin_b, self.b)
        resp = self.client.get(reverse('tienda:diseno_previa', args=['comercial']))
        self.assertContains(resp, 'Celular B')
        self.assertNotContains(resp, 'Celular A')


class SeguimientoTests(TemasBase):

    def test_seguimiento_lleva_al_pedido_con_su_codigo_y_solo_en_su_tienda(self):
        pedido, _ = services.crear_pedido(self.a, {self.pa_visible.producto_id: 1}, self.datos())
        resp = Client().get(self.publica(self.a, 'seguimiento') + f'?codigo={pedido.token}')
        self.assertRedirects(resp, self.publica(self.a, 'pedido', pedido.token))
        # Con la tienda B el mismo código no encuentra nada.
        resp = Client().get(self.publica(self.b, 'seguimiento') + f'?codigo={pedido.token}')
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'No encontramos un pedido')
        resp = Client().get(self.publica(self.a, 'seguimiento') + '?codigo=basura')
        self.assertContains(resp, 'No encontramos un pedido')


class MigracionDeDatosTests(TemasBase):

    def test_la_migracion_conserva_los_colores_personalizados(self):
        import importlib
        migracion = importlib.import_module('tienda.migrations.0002_temas_visuales')
        TiendaConfig.objects.filter(empresa=self.a).update(
            color_primario='#abcdef', color_secundario='#111111', usar_colores_del_tema=True)
        TiendaConfig.objects.filter(empresa=self.b).update(
            color_primario='#0d6efd', color_secundario='#212529', usar_colores_del_tema=True)
        migracion.conservar_colores_personalizados(django_apps, None)
        self.assertFalse(TiendaConfig.objects.get(empresa=self.a).usar_colores_del_tema)   # personalizó → se respeta
        self.assertTrue(TiendaConfig.objects.get(empresa=self.b).usar_colores_del_tema)    # de fábrica → paleta del tema


class DisenoV2Tests(TemasBase):
    """Orden del listado, relacionados, beneficios reales, fotos de categoría y ficha de producto."""

    def setUp(self):
        super().setUp()
        self.barato = self._producto(self.a, 'Aceite barato', 'A-3', stock=9, precio='10000', visible=True)
        self.caro = self._producto(self.a, 'Zapata cara', 'A-4', stock=9, precio='900000', visible=True)

    def nombres(self, resp):
        return [pe.producto.nombre for pe in resp.context['pagina']]

    def test_orden_por_precio_y_clave_invalida_se_ignora(self):
        url = self.publica(self.a) + '?ver=catalogo&orden='
        self.assertEqual(self.nombres(Client().get(url + 'precio_asc'))[0], 'Aceite barato')
        self.assertEqual(self.nombres(Client().get(url + 'precio_desc'))[0], 'Zapata cara')
        resp = Client().get(url + 'robar_datos;drop')
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.context['orden'], '')
        self.assertEqual(self.nombres(resp), sorted(self.nombres(resp)))   # orden por nombre

    def test_el_orden_no_filtra_otra_empresa(self):
        resp = Client().get(self.publica(self.a) + '?ver=catalogo&orden=recientes')
        self.assertNotIn('Celular B', self.nombres(resp))

    def test_productos_relacionados_son_de_la_misma_categoria_y_empresa(self):
        resp = Client().get(self.publica(self.a, 'producto', self.pa_visible.producto_id))
        nombres = [pe.producto.nombre for pe in resp.context['relacionados']]
        self.assertCountEqual(nombres, ['Aceite barato', 'Zapata cara'])   # sin el propio, sin ocultos, sin la empresa B
        self.assertNotContains(resp, 'Celular B')
        self.assertNotContains(resp, 'Oculto A')

    def test_la_ficha_ofrece_whatsapp_solo_si_hay_numero(self):
        url = self.publica(self.a, 'producto', self.pa_visible.producto_id)
        self.assertNotContains(Client().get(url), 'wa.me')
        TiendaConfig.objects.filter(empresa=self.a).update(whatsapp_contacto='+57 300 111 2233')
        resp = Client().get(url)
        self.assertContains(resp, 'https://wa.me/573001112233?text=Hola%2C%20me%20interesa%3A%20Celular%20A')

    def test_la_ficha_tiene_selector_de_cantidad_limitado_al_stock(self):
        resp = Client().get(self.publica(self.a, 'producto', self.pa_visible.producto_id))
        self.assertContains(resp, 'name="cantidad" value="1" min="1" max="3"')

    def test_los_beneficios_salen_de_la_configuracion_real(self):
        TiendaConfig.objects.filter(empresa=self.a).update(
            permite_recogida=False, permite_envio=False, whatsapp_contacto='', instrucciones_pago='')
        titulos = [b['titulo'] for b in services.beneficios(TiendaConfig.objects.get(empresa=self.a))]
        self.assertEqual(titulos, ['Existencias al día'])   # nada inventado
        TiendaConfig.objects.filter(empresa=self.a).update(permite_envio=True, whatsapp_contacto='3001112233')
        titulos = [b['titulo'] for b in services.beneficios(TiendaConfig.objects.get(empresa=self.a))]
        self.assertIn('Envío a domicilio', titulos)
        self.assertIn('Atención por WhatsApp', titulos)
        self.assertNotIn('Recoge en tienda', titulos)

    def test_la_categoria_usa_la_foto_de_un_producto_real_de_la_empresa(self):
        pa = self.pa_visible.producto
        pa.imagen.save('foto.png', png(), save=True)
        resp = Client().get(self.publica(self.a))
        categorias = resp.context['categorias_inicio']
        self.assertTrue(categorias[0].imagen_url.endswith(pa.imagen.name.split('/')[-1].split('.')[0]) or pa.imagen.name in categorias[0].imagen_url)
        # La empresa B no ve fotos de A.
        self.assertEqual(Client().get(self.publica(self.b)).context['categorias_inicio'][0].imagen_url, '')

    def test_el_banner_unico_de_la_tienda_anterior_se_usa_como_respaldo(self):
        config = TiendaConfig.objects.get(empresa=self.a)
        config.banner.save('viejo.png', png(), save=True)
        resp = Client().get(self.publica(self.a))
        self.assertEqual(len(resp.context['banners']['principal']), 1)
        self.assertContains(resp, config.banner.url)
        self.assertNotContains(Client().get(self.publica(self.b)), config.banner.url)

    def test_insignia_nuevo_en_productos_recien_habilitados(self):
        self.assertContains(Client().get(self.publica(self.a)), 'tv-etiqueta--nuevo')

    def test_carrito_muestra_resumen_y_sigue_funcionando(self):
        cliente = Client()
        cliente.post(self.publica(self.a, 'carrito_agregar', self.barato.producto_id), {'cantidad': 2})
        resp = cliente.get(self.publica(self.a, 'carrito'))
        self.assertContains(resp, 'Resumen del pedido')
        self.assertContains(resp, '20000')
        cliente.post(self.publica(self.a, 'carrito_quitar', self.barato.producto_id))
        self.assertContains(cliente.get(self.publica(self.a, 'carrito')), 'Tu carrito está vacío')


class GaleriaFotosTests(TemasBase):
    """Varias fotos por producto: carga, límites, aislamiento y presentación pública."""

    def setUp(self):
        super().setUp()
        self.url_a = reverse('tienda:producto_fotos', args=[self.pa_visible.pk])

    def subir(self, *archivos, url=None):
        return self.client.post(url or self.url_a, {'accion': 'subir', 'fotos': list(archivos)})

    def fotos(self, empresa=None):
        from tienda.models import TiendaProductoImagen
        return TiendaProductoImagen.objects.filter(empresa=empresa or self.a)

    def test_subir_varias_fotos_a_la_vez_las_optimiza(self):
        self.entrar(self.admin_a, self.a)
        resp = self.subir(png(3000, 1000), png(40, 40), png(200, 100))
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(self.fotos().count(), 3)
        self.assertTrue(all(f.imagen.width <= 1600 for f in self.fotos()))
        self.assertEqual([f.orden for f in self.fotos()], [0, 1, 2])

    def test_limite_maximo_de_fotos_por_producto(self):
        self.entrar(self.admin_a, self.a)
        self.subir(*[png() for _ in range(services.MAX_FOTOS_EXTRA + 1)])
        self.assertEqual(self.fotos().count(), 0)               # rechazado completo
        self.subir(*[png() for _ in range(services.MAX_FOTOS_EXTRA)])
        self.assertEqual(self.fotos().count(), services.MAX_FOTOS_EXTRA)
        self.subir(png())
        self.assertEqual(self.fotos().count(), services.MAX_FOTOS_EXTRA)

    def test_una_foto_invalida_no_impide_guardar_las_buenas(self):
        self.entrar(self.admin_a, self.a)
        falsa = SimpleUploadedFile('x.jpg', b'esto no es una imagen', content_type='image/jpeg')
        self.subir(png(), falsa, png())
        self.assertEqual(self.fotos().count(), 2)

    def test_foto_demasiado_pesada_se_rechaza(self):
        self.entrar(self.admin_a, self.a)
        pesada = SimpleUploadedFile('g.png', b'0' * (3 * 1024 * 1024 + 10), content_type='image/png')
        self.subir(pesada)
        self.assertEqual(self.fotos().count(), 0)

    def test_aislamiento_entre_empresas(self):
        self.entrar(self.admin_a, self.a)
        self.subir(png())
        foto = self.fotos().get()
        self.entrar(self.admin_b, self.b)
        # B no puede ver, subir ni borrar fotos del producto de A.
        self.assertEqual(self.client.get(self.url_a).status_code, 404)
        self.assertEqual(self.subir(png(), url=self.url_a).status_code, 404)
        borrar = reverse('tienda:producto_foto_eliminar', args=[self.pa_visible.pk, foto.pk])
        self.assertEqual(self.client.post(borrar).status_code, 404)
        # Tampoco usando su propio producto con la foto de A.
        borrar_cruzado = reverse('tienda:producto_foto_eliminar', args=[self.pb_visible.pk, foto.pk])
        self.assertEqual(self.client.post(borrar_cruzado).status_code, 404)
        self.assertEqual(self.fotos().count(), 1)

    def test_permisos_y_modulo_apagado(self):
        self.assertEqual(Client().get(self.url_a).status_code, 302)           # sin sesión → login
        self.entrar(self.admin_a, self.a)
        EmpresaModulo.objects.filter(empresa=self.a, modulo=self.modulo).update(activo=False)
        self.assertEqual(self.client.get(self.url_a).status_code, 403)
        self.assertEqual(self.subir(png()).status_code, 403)
        self.assertEqual(self.fotos().count(), 0)

    def test_eliminar_borra_el_registro_y_el_archivo(self):
        self.entrar(self.admin_a, self.a)
        self.subir(png())
        foto = self.fotos().get()
        ruta = foto.imagen.path
        import os
        self.assertTrue(os.path.exists(ruta))
        self.client.post(reverse('tienda:producto_foto_eliminar', args=[self.pa_visible.pk, foto.pk]))
        self.assertEqual(self.fotos().count(), 0)
        self.assertFalse(os.path.exists(ruta))

    def test_la_ficha_publica_muestra_principal_y_adicionales_en_orden(self):
        producto = self.pa_visible.producto
        producto.imagen.save('principal.png', png(), save=True)
        self.entrar(self.admin_a, self.a)
        self.subir(png(), png())
        primera, segunda = list(self.fotos())
        # Invertimos el orden: la segunda pasa a ir antes.
        self.client.post(self.url_a, {'accion': 'orden', f'orden_{primera.pk}': '5', f'orden_{segunda.pk}': '1'})
        resp = Client().get(self.publica(self.a, 'producto', producto.pk))
        self.assertEqual(len(resp.context['fotos']), 3)
        self.assertEqual(resp.context['fotos'][0], producto.imagen.url)
        self.assertEqual(resp.context['fotos'][1:], [segunda.imagen.url, primera.imagen.url])
        self.assertContains(resp, 'data-galeria')
        self.assertContains(resp, 'data-lightbox')
        self.assertContains(resp, 'foto 3 de 3')
        self.assertContains(resp, 'data-ir="2"')

    def test_una_sola_foto_no_muestra_controles_de_galeria(self):
        self.pa_visible.producto.imagen.save('unica.png', png(), save=True)
        resp = Client().get(self.publica(self.a, 'producto', self.pa_visible.producto_id))
        self.assertContains(resp, 'data-galeria')
        self.assertNotContains(resp, 'data-ir=')
        self.assertNotContains(resp, 'tv-galeria__nav')

    def test_las_fotos_de_una_empresa_no_salen_en_la_tienda_de_otra(self):
        self.entrar(self.admin_a, self.a)
        self.subir(png())
        url_foto = self.fotos().get().imagen.url
        self.assertNotContains(Client().get(self.publica(self.b)), url_foto)
        self.assertNotContains(Client().get(self.publica(self.b, 'producto', self.pb_visible.producto_id)), url_foto)

    def test_la_tarjeta_usa_la_primera_foto_adicional_como_alterna(self):
        self.pa_visible.producto.imagen.save('principal.png', png(), save=True)
        self.entrar(self.admin_a, self.a)
        self.subir(png(), png())
        primera = self.fotos().first()
        resp = Client().get(self.publica(self.a))
        self.assertContains(resp, 'tv-card__alt')
        self.assertContains(resp, f'src="{primera.imagen.url}"')
        self.assertContains(resp, 'tv-card--alt')

    def test_el_catalogo_admin_muestra_la_cantidad_de_fotos(self):
        self.entrar(self.admin_a, self.a)
        self.subir(png(), png())
        resp = self.client.get(reverse('tienda:catalogo'))
        fila = next(f for f in resp.context['filas'] if f['pe'].pk == self.pa_visible.pk)
        self.assertEqual(fila['fotos'], 2)


# ===================================================================== Pagos en línea (Wompi)
import hashlib
import json
from datetime import timedelta
from decimal import Decimal
from unittest import mock

from django.core.management import call_command
from django.utils import timezone

from tienda import cifrado
from tienda.models import PagoOnline, PagoWebhook
from tienda.pagos import wompi

LLAVE = 'pub_test_abc123'
INTEGRIDAD = 'test_integrity_secreto123'
EVENTOS = 'test_events_secreto456'


class PagosBase(TemasBase):

    def setUp(self):
        super().setUp()
        self.activar_pagos(self.a)

    def activar_pagos(self, empresa, **extra):
        campos = dict(
            pago_en_linea=True, wompi_llave_publica=LLAVE, pago_manual_permitido=True, minutos_pago=30,
            wompi_secreto_integridad=cifrado.cifrar(INTEGRIDAD), wompi_secreto_eventos=cifrado.cifrar(EVENTOS))
        campos.update(extra)
        TiendaConfig.objects.filter(empresa=empresa).update(**campos)

    def comprar_en_linea(self, cliente=None, cantidad=1, medio='en_linea'):
        cliente = cliente or Client()
        cliente.post(self.publica(self.a, 'carrito_agregar', self.pa_visible.producto_id), {'cantidad': cantidad})
        datos = self.datos(clave=uuid.uuid4().hex)
        datos['medio_pago'] = medio
        resp = cliente.post(self.publica(self.a, 'checkout'), datos)
        return resp, PedidoOnline.objects.filter(empresa=self.a).order_by('-id').first()

    def evento(self, pago, estado='APPROVED', centavos=None, tx_id='tx-0001', secreto=EVENTOS, ts=1700000000):
        centavos = wompi.a_centavos(pago.monto) if centavos is None else centavos
        firma = hashlib.sha256(f'{tx_id}{estado}{centavos}{ts}{secreto}'.encode()).hexdigest()
        return {
            'event': 'transaction.updated', 'timestamp': ts,
            'data': {'transaction': {'id': tx_id, 'status': estado, 'amount_in_cents': centavos,
                                     'reference': pago.referencia, 'currency': 'COP', 'payment_method_type': 'CARD'}},
            'signature': {'properties': ['transaction.id', 'transaction.status', 'transaction.amount_in_cents'], 'checksum': firma},
        }

    def enviar(self, evento, empresa=None, cuerpo=None):
        url = reverse('tienda_publica:wompi_eventos', args=[(empresa or self.a).slug])
        return Client().post(url, data=cuerpo if cuerpo is not None else json.dumps(evento), content_type='application/json')

    def pago_de(self, pedido):
        return pedido.pagos.order_by('-id').first()


class FirmaYUrlTests(PagosBase):

    def test_firma_de_integridad_coincide_con_el_ejemplo_de_la_documentacion(self):
        self.assertEqual(
            wompi.firma_integridad('sk8-438k4-xmxm392-sn2m', 2490000, 'COP', 'prod_integrity_Z5mMke9x0k8gpErbDqwrJXMqsI6SFli6'),
            '37c8407747e595535433ef8f6a811d853cd943046624a0ec04662b17bbf33bf5')

    def test_el_monto_se_convierte_a_centavos(self):
        self.assertEqual(wompi.a_centavos(Decimal('100000.00')), 10000000)
        self.assertEqual(wompi.a_centavos(Decimal('1999.99')), 199999)

    def test_url_de_checkout_trae_monto_referencia_y_firma_correctos(self):
        from urllib.parse import parse_qs, urlparse
        url = wompi.url_checkout(LLAVE, INTEGRIDAD, 'REF-1', Decimal('150000'), 'https://t.co/pedido/',
                                 cliente={'email': 'a@b.co', 'nombre': 'Ana', 'telefono': '3001112233'})
        partes = urlparse(url)
        q = {k: v[0] for k, v in parse_qs(partes.query).items()}
        self.assertEqual(f'{partes.scheme}://{partes.netloc}{partes.path}', 'https://checkout.wompi.co/p/')
        self.assertEqual((q['public-key'], q['currency'], q['amount-in-cents'], q['reference']), (LLAVE, 'COP', '15000000', 'REF-1'))
        self.assertEqual(q['signature:integrity'], hashlib.sha256(f'REF-1' f'15000000COP{INTEGRIDAD}'.encode()).hexdigest())
        self.assertEqual((q['customer-data:email'], q['customer-data:phone-number'], q['customer-data:phone-number-prefix']),
                         ('a@b.co', '3001112233', '+57'))
        self.assertNotIn(INTEGRIDAD, url)   # el secreto jamás viaja en la URL

    def test_ambiente_se_deduce_de_la_llave(self):
        self.assertEqual(wompi.ambiente_de('pub_test_x'), 'sandbox')
        self.assertEqual(wompi.ambiente_de('pub_prod_x'), 'produccion')
        self.assertIsNone(wompi.ambiente_de('otra'))

    def test_verificar_evento_exige_firma_valida_y_campos_firmados(self):
        pedido = self.comprar_en_linea()[1]
        ev = self.evento(self.pago_de(pedido))
        self.assertTrue(wompi.verificar_evento(ev, EVENTOS))
        self.assertFalse(wompi.verificar_evento(ev, 'test_events_otro'))
        ev['data']['transaction']['status'] = 'DECLINED'          # alterado → firma no coincide
        self.assertFalse(wompi.verificar_evento(ev, EVENTOS))
        ev = self.evento(self.pago_de(pedido))
        ev['signature']['properties'] = ['transaction.id']         # firma que no cubre estado ni monto
        self.assertFalse(wompi.verificar_evento(ev, EVENTOS))


class CheckoutEnLineaTests(PagosBase):

    def test_checkout_en_linea_crea_pedido_pendiente_y_redirige_a_wompi(self):
        resp, pedido = self.comprar_en_linea()
        self.assertEqual(resp.status_code, 302)
        self.assertTrue(resp['Location'].startswith('https://checkout.wompi.co/p/?'))
        self.assertEqual((pedido.medio_pago, pedido.estado_pago, pedido.estado), ('en_linea', 'pendiente', 'pendiente'))
        self.assertTrue(pedido.stock_reservado)
        self.assertEqual(self.stock(self.pa_visible), 2)
        self.assertIsNotNone(pedido.pago_vence_en)
        pago = self.pago_de(pedido)
        self.assertEqual((pago.estado, pago.monto, pago.empresa_id), ('pendiente', pedido.total, self.a.pk))
        self.assertIn(f'amount-in-cents={wompi.a_centavos(pedido.total)}', resp['Location'])
        self.assertIn(pago.referencia, resp['Location'])
        self.assertIn(f'/tienda/{self.a.slug}/pedido/{pedido.token}/', resp['Location'].replace('%2F', '/').replace('%3A', ':'))

    def test_el_monto_no_puede_ser_manipulado_desde_el_navegador(self):
        cliente = Client()
        cliente.post(self.publica(self.a, 'carrito_agregar', self.pa_visible.producto_id), {'cantidad': 1})
        datos = self.datos(clave=uuid.uuid4().hex); datos.update({'medio_pago': 'en_linea', 'total': '1', 'monto': '1', 'amount_in_cents': '100'})
        resp = cliente.post(self.publica(self.a, 'checkout'), datos)
        self.assertIn('amount-in-cents=10000000', resp['Location'])   # 100000 pesos, del servidor

    def test_el_checkout_muestra_las_opciones_de_pago_una_sola_vez(self):
        cliente = Client()
        cliente.post(self.publica(self.a, 'carrito_agregar', self.pa_visible.producto_id), {'cantidad': 1})
        resp = cliente.get(self.publica(self.a, 'checkout'))
        self.assertContains(resp, 'name="medio_pago"', count=2)          # en línea + manual, sin duplicados
        self.assertContains(resp, 'Continuar al pago')
        TiendaConfig.objects.filter(empresa=self.a).update(pago_en_linea=False)
        resp = cliente.get(self.publica(self.a, 'checkout'))
        self.assertNotContains(resp, 'name="medio_pago"')                # sin pasarela no hay selector
        self.assertContains(resp, 'Confirmar pedido')

    def test_pago_manual_sigue_funcionando_igual(self):
        resp, pedido = self.comprar_en_linea(medio='manual')
        self.assertEqual(resp.status_code, 302)
        self.assertIn(f'/pedido/{pedido.token}/', resp['Location'])
        self.assertEqual((pedido.medio_pago, pedido.estado_pago, pedido.pago_vence_en), ('manual', 'no_aplica', None))
        self.assertEqual(pedido.pagos.count(), 0)

    def test_solo_en_linea_si_el_pago_manual_esta_desactivado(self):
        self.activar_pagos(self.a, pago_manual_permitido=False)
        n = PedidoOnline.objects.count()
        resp, _ = self.comprar_en_linea(medio='manual')
        self.assertEqual(resp.status_code, 200)                         # el formulario rechaza la opción no ofrecida
        self.assertEqual(PedidoOnline.objects.count(), n)
        with self.assertRaises(services.TiendaError):                   # y el servicio también lo impide
            services.crear_pedido(self.a, {self.pa_visible.producto_id: 1}, {**self.datos(), 'medio_pago': 'manual'}, clave='k1')

    def test_sin_configuracion_completa_no_se_ofrece_pago_en_linea(self):
        TiendaConfig.objects.filter(empresa=self.a).update(wompi_secreto_eventos='')
        n = PedidoOnline.objects.count()
        resp, _ = self.comprar_en_linea(medio='en_linea')
        self.assertEqual(resp.status_code, 200)                         # opción no ofrecida → el formulario la rechaza
        self.assertEqual(PedidoOnline.objects.count(), n)
        resp, pedido = self.comprar_en_linea(medio='manual')            # y el pago manual sigue disponible
        self.assertEqual(pedido.medio_pago, 'manual')
        with self.assertRaises(services.TiendaError):
            services.crear_pedido(self.a, {self.pa_visible.producto_id: 1}, {**self.datos(), 'medio_pago': 'en_linea'}, clave='k2')

    def test_la_pagina_del_pedido_ofrece_pagar_y_reintentar(self):
        _, pedido = self.comprar_en_linea()
        resp = Client().get(self.publica(self.a, 'pedido', pedido.token))
        self.assertContains(resp, 'Pago pendiente')
        self.assertContains(resp, 'Pagar ahora')
        resp = Client().post(self.publica(self.a, 'pedido_pagar', pedido.token))
        self.assertEqual(resp.status_code, 302)
        self.assertTrue(resp['Location'].startswith('https://checkout.wompi.co/'))
        self.assertEqual(pedido.pagos.count(), 2)
        self.assertEqual(len({p.referencia for p in pedido.pagos.all()}), 2)   # referencia nueva por intento

    def test_maximo_de_intentos_de_pago(self):
        _, pedido = self.comprar_en_linea()
        for _ in range(services.MAX_INTENTOS_PAGO + 2):
            Client().post(self.publica(self.a, 'pedido_pagar', pedido.token))
        self.assertEqual(pedido.pagos.count(), services.MAX_INTENTOS_PAGO)

    def test_no_se_puede_pagar_el_pedido_de_otra_tienda(self):
        _, pedido = self.comprar_en_linea()
        resp = Client().post(self.publica(self.b, 'pedido_pagar', pedido.token))
        self.assertEqual(resp.status_code, 404)


class WebhookTests(PagosBase):

    def setUp(self):
        super().setUp()
        _, self.pedido = self.comprar_en_linea()
        self.pago = self.pago_de(self.pedido)

    def recargar(self):
        self.pedido.refresh_from_db(); self.pago.refresh_from_db()

    def test_pago_aprobado_confirma_el_pedido(self):
        resp = self.enviar(self.evento(self.pago))
        self.assertEqual(resp.status_code, 200)
        self.recargar()
        self.assertEqual((self.pedido.estado_pago, self.pedido.estado), ('aprobado', 'confirmado'))
        self.assertIsNotNone(self.pedido.pago_aprobado_en)
        self.assertEqual((self.pago.estado, self.pago.transaccion_id, self.pago.metodo), ('aprobado', 'tx-0001', 'CARD'))
        self.assertTrue(PagoWebhook.objects.filter(empresa=self.a, firma_valida=True).exists())
        self.assertIn('Pago aprobado', self.pedido.eventos.last().nota)

    def test_firma_invalida_se_rechaza_y_no_cambia_nada(self):
        ev = self.evento(self.pago, secreto='test_events_falso')
        self.assertEqual(self.enviar(ev).status_code, 400)
        self.recargar()
        self.assertEqual((self.pedido.estado_pago, self.pedido.estado, self.pago.estado), ('pendiente', 'pendiente', 'pendiente'))
        self.assertTrue(PagoWebhook.objects.filter(empresa=self.a, firma_valida=False).exists())

    def test_monto_distinto_nunca_aprueba(self):
        self.enviar(self.evento(self.pago, centavos=100))
        self.recargar()
        self.assertEqual((self.pedido.estado_pago, self.pedido.estado, self.pago.estado), ('pendiente', 'pendiente', 'error'))

    def test_el_evento_es_idempotente(self):
        for _ in range(3):
            self.assertEqual(self.enviar(self.evento(self.pago)).status_code, 200)
        self.recargar()
        self.assertEqual(self.pedido.estado, 'confirmado')
        self.assertEqual(self.pedido.eventos.filter(estado_nuevo='confirmado').count(), 1)

    def test_un_pago_aprobado_no_se_degrada(self):
        self.enviar(self.evento(self.pago))
        self.enviar(self.evento(self.pago, estado='DECLINED', tx_id='tx-0002'))
        self.recargar()
        self.assertEqual((self.pedido.estado_pago, self.pago.estado), ('aprobado', 'aprobado'))

    def test_pago_rechazado_deja_reintentar_y_conserva_el_stock(self):
        self.enviar(self.evento(self.pago, estado='DECLINED'))
        self.recargar()
        self.assertEqual((self.pedido.estado_pago, self.pedido.estado, self.pedido.stock_reservado), ('rechazado', 'pendiente', True))
        self.assertEqual(self.stock(self.pa_visible), 2)
        resp = Client().post(self.publica(self.a, 'pedido_pagar', self.pedido.token))
        self.assertEqual(resp.status_code, 302)
        nuevo = self.pago_de(self.pedido)
        self.assertNotEqual(nuevo.pk, self.pago.pk)
        self.enviar(self.evento(nuevo, tx_id='tx-0003'))
        self.recargar()
        self.assertEqual((self.pedido.estado_pago, self.pedido.estado), ('aprobado', 'confirmado'))

    def test_el_evento_de_una_empresa_no_afecta_a_otra(self):
        # La empresa B configura sus propias llaves; un evento válido para A enviado a B se ignora.
        TiendaConfig.objects.filter(empresa=self.b).update(
            pago_en_linea=True, wompi_llave_publica=LLAVE, wompi_secreto_integridad=cifrado.cifrar(INTEGRIDAD),
            wompi_secreto_eventos=cifrado.cifrar(EVENTOS))
        resp = self.enviar(self.evento(self.pago), empresa=self.b)
        self.assertEqual(resp.status_code, 200)              # firma válida (mismos secretos) pero referencia ajena
        self.recargar()
        self.assertEqual((self.pedido.estado_pago, self.pago.estado), ('pendiente', 'pendiente'))
        self.assertEqual(PagoWebhook.objects.get(empresa=self.b).resultado, 'referencia desconocida')

    def test_secretos_de_una_empresa_no_validan_eventos_de_otra(self):
        TiendaConfig.objects.filter(empresa=self.b).update(
            pago_en_linea=True, wompi_llave_publica=LLAVE, wompi_secreto_integridad=cifrado.cifrar(INTEGRIDAD),
            wompi_secreto_eventos=cifrado.cifrar('test_events_de_B'))
        self.assertEqual(self.enviar(self.evento(self.pago), empresa=self.b).status_code, 400)

    def test_peticiones_invalidas(self):
        url = reverse('tienda_publica:wompi_eventos', args=[self.a.slug])
        self.assertEqual(Client().get(url).status_code, 405)
        self.assertEqual(self.enviar(None, cuerpo='esto no es json').status_code, 400)
        self.assertEqual(self.enviar(None, cuerpo='{}').status_code, 400)
        self.assertEqual(self.enviar(None, cuerpo='x' * (65 * 1024)).status_code, 413)
        TiendaConfig.objects.filter(empresa=self.a).update(wompi_secreto_eventos='')
        self.assertEqual(self.enviar(self.evento(self.pago)).status_code, 404)    # sin configuración

    def test_no_exige_csrf_pero_si_firma(self):
        cliente = Client(enforce_csrf_checks=True)
        resp = cliente.post(reverse('tienda_publica:wompi_eventos', args=[self.a.slug]),
                            data=json.dumps(self.evento(self.pago)), content_type='application/json')
        self.assertEqual(resp.status_code, 200)

    def test_evento_de_otro_tipo_se_ignora(self):
        ev = self.evento(self.pago); ev['event'] = 'nequi_token.updated'
        self.assertEqual(self.enviar(ev).status_code, 200)
        self.recargar()
        self.assertEqual(self.pedido.estado_pago, 'pendiente')

    def test_la_tienda_cerrada_igual_procesa_pagos(self):
        TiendaConfig.objects.filter(empresa=self.a).update(publicada=False)
        self.assertEqual(self.enviar(self.evento(self.pago)).status_code, 200)
        self.recargar()
        self.assertEqual(self.pedido.estado_pago, 'aprobado')


class RetornoDeLaPasarelaTests(PagosBase):

    def setUp(self):
        super().setUp()
        _, self.pedido = self.comprar_en_linea()
        self.pago = self.pago_de(self.pedido)

    def tx(self, **extra):
        datos = {'id': 'tx-9001', 'status': 'APPROVED', 'reference': self.pago.referencia,
                 'amount_in_cents': wompi.a_centavos(self.pago.monto), 'currency': 'COP', 'payment_method_type': 'PSE'}
        datos.update(extra)
        return datos

    def volver(self, tx_id='tx-9001'):
        return Client().get(self.publica(self.a, 'pedido', self.pedido.token) + f'?id={tx_id}')

    def test_al_volver_se_confirma_con_wompi_y_se_aprueba(self):
        with mock.patch('tienda.pagos.wompi.consultar_transaccion', return_value=self.tx()) as consulta:
            resp = self.volver()
        consulta.assert_called_once_with(LLAVE, 'tx-9001')
        self.pedido.refresh_from_db()
        self.assertEqual((self.pedido.estado_pago, self.pedido.estado), ('aprobado', 'confirmado'))
        self.assertContains(resp, '¡Pago recibido!')

    def test_no_se_confia_en_lo_que_diga_la_url(self):
        with mock.patch('tienda.pagos.wompi.consultar_transaccion', return_value=self.tx(status='DECLINED')):
            self.volver()
        self.pedido.refresh_from_db()
        self.assertEqual(self.pedido.estado_pago, 'rechazado')

    def test_una_transaccion_de_otro_pedido_no_aprueba_este(self):
        with mock.patch('tienda.pagos.wompi.consultar_transaccion', return_value=self.tx(reference='GLT1-999-1-abcdef')):
            self.volver()
        self.pedido.refresh_from_db()
        self.assertEqual(self.pedido.estado_pago, 'pendiente')

    def test_identificador_invalido_no_consulta_nada(self):
        with mock.patch('tienda.pagos.wompi.consultar_transaccion') as consulta:
            self.volver("x';drop")
            consulta.assert_not_called()

    def test_si_wompi_no_responde_no_falla_y_avisa(self):
        with mock.patch('tienda.pagos.wompi.consultar_transaccion', return_value=None):
            resp = self.volver()
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'Estamos confirmando tu pago')
        self.pedido.refresh_from_db()
        self.assertEqual(self.pedido.estado_pago, 'pendiente')

    def test_la_consulta_a_la_api_usa_el_ambiente_correcto(self):
        with mock.patch('tienda.pagos.wompi._get', return_value={'data': {'id': 'tx-0001'}}) as get:
            self.assertEqual(wompi.consultar_transaccion('pub_test_x', 'tx-0001'), {'id': 'tx-0001'})
            get.assert_called_once_with('https://sandbox.wompi.co/v1/transactions/tx-0001', 8)
            get.reset_mock()
            wompi.consultar_transaccion('pub_prod_x', 'tx-0001')
            self.assertTrue(get.call_args[0][0].startswith('https://production.wompi.co/v1/'))
        with mock.patch('tienda.pagos.wompi._get', side_effect=OSError):
            self.assertIsNone(wompi.consultar_transaccion('pub_test_x', 'tx-0001'))


class VencimientoYPagoTardioTests(PagosBase):

    def setUp(self):
        super().setUp()
        _, self.pedido = self.comprar_en_linea(cantidad=2)
        self.pago = self.pago_de(self.pedido)

    def vencer(self):
        PedidoOnline.objects.filter(pk=self.pedido.pk).update(pago_vence_en=timezone.now() - timedelta(minutes=1))

    def test_pedido_vencido_se_cancela_y_devuelve_el_stock(self):
        self.assertEqual(self.stock(self.pa_visible), 1)
        self.vencer()
        self.assertEqual(services.liberar_pedidos_vencidos(), 1)
        self.pedido.refresh_from_db()
        self.assertEqual((self.pedido.estado, self.pedido.estado_pago, self.pedido.stock_reservado), ('cancelado', 'expirado', False))
        self.assertEqual(self.stock(self.pa_visible), 3)
        self.assertEqual(services.liberar_pedidos_vencidos(), 0)          # idempotente
        self.assertEqual(self.stock(self.pa_visible), 3)                  # no devuelve dos veces

    def test_no_toca_pedidos_pagados_manuales_ni_vigentes(self):
        self.enviar(self.evento(self.pago))                               # pagado
        _, manual = self.comprar_en_linea(medio='manual')
        _, vigente = self.comprar_en_linea()
        PedidoOnline.objects.filter(pk__in=[self.pedido.pk, manual.pk]).update(pago_vence_en=timezone.now() - timedelta(hours=1))
        self.assertEqual(services.liberar_pedidos_vencidos(), 0)
        estados = dict(PedidoOnline.objects.values_list('pk', 'estado'))
        self.assertEqual((estados[self.pedido.pk], estados[manual.pk], estados[vigente.pk]), ('confirmado', 'pendiente', 'pendiente'))

    def test_crear_un_pedido_libera_antes_las_reservas_vencidas(self):
        self.vencer()
        self.assertEqual(self.stock(self.pa_visible), 1)                  # quedaba 1 por la reserva
        resp, nuevo = self.comprar_en_linea(cantidad=3)                   # necesita las 3 unidades
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(nuevo.items.first().cantidad, 3)
        self.pedido.refresh_from_db()
        self.assertEqual(self.pedido.estado, 'cancelado')

    def test_el_comando_libera_pedidos_vencidos(self):
        self.vencer()
        salida = __import__('io').StringIO()
        call_command('expirar_pedidos_sin_pago', stdout=salida)
        self.assertIn('Pedidos liberados: 1', salida.getvalue())

    def test_no_se_puede_pagar_un_pedido_vencido(self):
        self.vencer()
        resp = Client().post(self.publica(self.a, 'pedido_pagar', self.pedido.token), follow=True)
        self.assertEqual(self.pedido.pagos.count(), 1)
        self.assertContains(resp, 'Pedido cancelado')

    def test_pago_tardio_reactiva_el_pedido_si_hay_existencias(self):
        self.vencer(); services.liberar_pedidos_vencidos()
        self.assertEqual(self.stock(self.pa_visible), 3)
        self.enviar(self.evento(self.pago))
        self.pedido.refresh_from_db()
        self.assertEqual((self.pedido.estado, self.pedido.estado_pago, self.pedido.stock_reservado), ('confirmado', 'aprobado', True))
        self.assertEqual(self.stock(self.pa_visible), 1)
        self.assertIn('reactivado', self.pedido.eventos.last().nota)

    def test_pago_tardio_sin_existencias_queda_marcado_para_reembolso(self):
        self.vencer(); services.liberar_pedidos_vencidos()
        ProductoEmpresa.objects.filter(pk=self.pa_visible.pk).update(stock=1)     # otro comprador se llevó el resto
        self.enviar(self.evento(self.pago))
        self.pedido.refresh_from_db()
        self.assertEqual((self.pedido.estado, self.pedido.estado_pago, self.pedido.stock_reservado), ('cancelado', 'aprobado', False))
        self.assertEqual(self.stock(self.pa_visible), 1)                          # no se tocó
        self.assertIn('reembolsa', self.pedido.eventos.last().nota.lower())


class PedidoPagadoOperacionTests(PagosBase):

    def setUp(self):
        super().setUp()
        _, self.pedido = self.comprar_en_linea()
        self.pago = self.pago_de(self.pedido)

    def test_pedido_sin_pagar_no_avanza_pero_se_puede_cancelar(self):
        with self.assertRaises(services.TiendaError):
            services.cambiar_estado(self.pedido.pk, self.a, 'confirmado')
        services.cambiar_estado(self.pedido.pk, self.a, 'cancelado')
        self.assertEqual(self.stock(self.pa_visible), 3)

    def test_cancelar_un_pedido_pagado_deja_aviso_de_reembolso(self):
        self.enviar(self.evento(self.pago))
        services.cambiar_estado(self.pedido.pk, self.a, 'cancelado')
        self.assertIn('reembolsa', self.pedido.eventos.last().nota.lower())

    def test_la_venta_de_un_pedido_pagado_usa_pago_en_linea_y_no_efectivo(self):
        from cashregister.models import CashSession
        from company.models import Company, PaymentMethod
        from tienda.tests import arqueo
        self.enviar(self.evento(self.pago))
        for estado in ('en_preparacion', 'listo', 'entregado'):
            services.cambiar_estado(self.pedido.pk, self.a, estado)
        CashSession.objects.create(empresa=self.a, usuario=self.admin_a, saldo_inicial=0,
                                   apertura_denominaciones=arqueo(**{'100000': 1}))
        efectivo = Company.para_empresa(self.a).metodos_pago.create(nombre='Efectivo', codigo='efectivo', afecta_caja=True)
        # Aunque se pida "efectivo", un pedido pagado en línea se registra como pago en línea.
        venta = services.facturar_pedido(self.pedido.pk, self.a, self.admin_a, efectivo.pk if efectivo else None)
        self.assertEqual(venta.metodo_pago, 'wompi')
        self.assertFalse(PaymentMethod.objects.get(company__empresa=self.a, codigo='wompi').afecta_caja)
        self.assertEqual(venta.total, self.pedido.total)

    def test_no_se_factura_un_pedido_en_linea_sin_pago_aprobado(self):
        from cashregister.models import CashSession
        from tienda.tests import arqueo
        PedidoOnline.objects.filter(pk=self.pedido.pk).update(estado='entregado')
        CashSession.objects.create(empresa=self.a, usuario=self.admin_a, saldo_inicial=0,
                                   apertura_denominaciones=arqueo(**{'100000': 1}))
        with self.assertRaises(services.TiendaError):
            services.facturar_pedido(self.pedido.pk, self.a, self.admin_a, None)

    def test_el_detalle_admin_muestra_el_estado_del_pago(self):
        self.enviar(self.evento(self.pago))
        self.entrar(self.admin_a, self.a)
        resp = self.client.get(reverse('tienda:pedido_detalle', args=[self.pedido.pk]))
        self.assertContains(resp, 'En línea (Wompi)')
        self.assertContains(resp, 'Pagado')
        self.assertContains(resp, self.pago.referencia)
        self.assertEqual(self.client.get(reverse('tienda:pedidos')).status_code, 200)


class ConfiguracionDePagosTests(TemasBase):

    def guardar(self, **extra):
        datos = {'pago_en_linea': 'on', 'wompi_llave_publica': LLAVE, 'secreto_integridad': INTEGRIDAD,
                 'secreto_eventos': EVENTOS, 'pago_manual_permitido': 'on', 'minutos_pago': '30'}
        datos.update(extra)
        datos = {k: v for k, v in datos.items() if v is not None}
        return self.client.post(reverse('tienda:pagos'), datos)

    def config(self, empresa=None):
        return TiendaConfig.objects.get(empresa=empresa or self.a)

    def test_los_secretos_se_guardan_cifrados_y_nunca_se_muestran(self):
        self.entrar(self.admin_a, self.a)
        self.assertEqual(self.guardar().status_code, 302)
        config = self.config()
        self.assertNotIn(INTEGRIDAD, config.wompi_secreto_integridad)
        self.assertNotIn(EVENTOS, config.wompi_secreto_eventos)
        self.assertEqual(cifrado.descifrar(config.wompi_secreto_integridad), INTEGRIDAD)
        self.assertTrue(config.pago_en_linea_disponible)
        resp = self.client.get(reverse('tienda:pagos'))
        self.assertNotContains(resp, INTEGRIDAD)
        self.assertNotContains(resp, EVENTOS)
        self.assertNotContains(resp, config.wompi_secreto_integridad)
        self.assertContains(resp, 'Guardado cifrado')
        self.assertContains(resp, f'/tienda/{self.a.slug}/pagos/wompi/eventos/')

    def test_dejar_en_blanco_conserva_los_secretos(self):
        self.entrar(self.admin_a, self.a)
        self.guardar()
        antes = self.config().wompi_secreto_integridad
        self.guardar(secreto_integridad='', secreto_eventos='', minutos_pago='45')
        config = self.config()
        self.assertEqual(config.wompi_secreto_integridad, antes)
        self.assertEqual(config.minutos_pago, 45)
        self.assertTrue(config.pago_en_linea_disponible)

    def test_validaciones_de_llaves_y_ambiente(self):
        self.entrar(self.admin_a, self.a)
        self.guardar(wompi_llave_publica='llave_invalida')
        self.assertFalse(self.config().pago_en_linea)
        self.guardar(secreto_integridad='prod_integrity_xxx')               # ambiente distinto al de la llave
        self.assertFalse(self.config().pago_en_linea)
        self.guardar(secreto_eventos=None, secreto_integridad=INTEGRIDAD)   # faltan secretos para activar
        self.assertFalse(self.config().pago_en_linea)
        self.guardar(minutos_pago='5')
        self.assertFalse(self.config().pago_en_linea)

    def test_activar_crea_el_metodo_de_pago_en_linea_sin_afectar_caja(self):
        from company.models import PaymentMethod
        self.entrar(self.admin_a, self.a)
        self.guardar()
        metodo = PaymentMethod.objects.get(company__empresa=self.a, codigo='wompi')
        self.assertFalse(metodo.afecta_caja)

    def test_solo_el_admin_y_solo_de_su_empresa(self):
        vendedor = CustomUser.objects.create_user(username='vend2', password='x', role='vendedor', empresa=self.a, email='v2@a.com')
        self.entrar(vendedor, self.a)
        inicio = reverse('dashboard:index')
        self.assertRedirects(self.client.get(reverse('tienda:pagos')), inicio, fetch_redirect_response=False)
        self.assertRedirects(self.guardar(), inicio, fetch_redirect_response=False)
        self.assertEqual(self.config(self.a).wompi_llave_publica, '')
        self.entrar(self.admin_b, self.b)
        self.guardar(wompi_llave_publica='pub_test_deB')
        self.assertEqual(self.config(self.a).wompi_llave_publica, '')
        self.assertEqual(self.config(self.b).wompi_llave_publica, 'pub_test_deB')
        self.assertNotContains(self.client.get(reverse('tienda:pagos')), LLAVE)

    def test_modulo_apagado_bloquea_la_configuracion(self):
        self.entrar(self.admin_a, self.a)
        EmpresaModulo.objects.filter(empresa=self.a, modulo=self.modulo).update(activo=False)
        self.assertEqual(self.client.get(reverse('tienda:pagos')).status_code, 403)

    def test_probar_conexion_informa_sin_exponer_secretos(self):
        self.entrar(self.admin_a, self.a)
        self.guardar()
        with mock.patch('tienda.pagos.wompi._get', return_value={'data': {'name': 'Mi Comercio'}}):
            resp = self.client.post(reverse('tienda:pagos'), {'accion': 'probar'}, follow=True)
        self.assertContains(resp, 'Conexión correcta con Wompi')
        with mock.patch('tienda.pagos.wompi._get', side_effect=OSError):
            resp = self.client.post(reverse('tienda:pagos'), {'accion': 'probar'}, follow=True)
        self.assertContains(resp, 'No pudimos comunicarnos con Wompi')

    def test_secretos_ilegibles_se_detectan_y_desactivan_el_cobro(self):
        TiendaConfig.objects.filter(empresa=self.a).update(
            pago_en_linea=True, wompi_llave_publica=LLAVE, wompi_secreto_integridad='basura', wompi_secreto_eventos='basura')
        self.assertFalse(self.config().pago_en_linea_disponible)
        self.entrar(self.admin_a, self.a)
        self.assertContains(self.client.get(reverse('tienda:pagos')), 'ya no se pueden leer')

    def test_el_cifrado_es_reversible_y_tolera_datos_corruptos(self):
        self.assertEqual(cifrado.descifrar(cifrado.cifrar('hola')), 'hola')
        self.assertIsNone(cifrado.descifrar('no-es-un-token'))
        self.assertIsNone(cifrado.descifrar(''))
        self.assertNotEqual(cifrado.cifrar('hola'), cifrado.cifrar('hola'))    # cada cifrado es distinto

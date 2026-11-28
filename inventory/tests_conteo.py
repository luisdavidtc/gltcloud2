"""Pruebas del Conteo físico de inventario."""

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from inventory import services
from inventory.models import Category, ConteoFisico, ConteoFisicoLinea, Product, ProductoEmpresa
from platform_admin.models import EmpresaModulo, Modulo
from tenants.models import Empresa

CustomUser = get_user_model()
E = ConteoFisico.Estado


class ConteoFisicoTests(TestCase):

    def setUp(self):
        self.matriz = Empresa.objects.create(nombre_comercial='Matriz', nit='900500500-1', es_principal=True)
        self.bogota = Empresa.objects.create(nombre_comercial='Bogota', nit='900500500-2', empresa_principal=self.matriz)
        self.ajena = Empresa.objects.create(nombre_comercial='Ajena', nit='900600600-1')
        modulo, _ = Modulo.objects.get_or_create(codigo='inventario', defaults={'nombre': 'Inventario'})
        for e in (self.matriz, self.bogota, self.ajena):
            EmpresaModulo.objects.create(empresa=e, modulo=modulo, activo=True)
        ventas, _ = Modulo.objects.get_or_create(codigo='ventas', defaults={'nombre': 'Ventas'})
        EmpresaModulo.objects.create(empresa=self.matriz, modulo=ventas, activo=True)

        self.dueno = CustomUser.objects.create_user(
            username='dueno', password='x', role='admin', empresa=self.matriz, email='d@m.com')
        self.admin_bogota = CustomUser.objects.create_user(
            username='admb', password='x', role='admin', empresa=self.bogota, email='a@b.com')
        self.bodega = CustomUser.objects.create_user(
            username='bodega', password='x', role='inventario', empresa=self.matriz, email='b@m.com')
        self.vendedor = CustomUser.objects.create_user(
            username='vend', password='x', role='vendedor', empresa=self.matriz, email='v@m.com')
        self.admin_ajena = CustomUser.objects.create_user(
            username='admx', password='x', role='admin', empresa=self.ajena, email='x@x.com')

        self.cat = Category.objects.create(empresa=self.matriz, nombre='Cables')
        self.cat2 = Category.objects.create(empresa=self.matriz, nombre='Otros')
        self.p1 = self._producto('P1', 'Cable HDMI', self.cat, 20, 1000)
        self.p2 = self._producto('P2', 'Cable USB', self.cat, 5, 500)
        self.p3 = self._producto('P3', 'Mouse', self.cat2, 7, 3000)

    def _producto(self, codigo, nombre, cat, stock, costo):
        p = Product.objects.create(empresa=self.matriz, codigo=codigo, nombre=nombre, categoria=cat)
        ProductoEmpresa.objects.create(producto=p, empresa=self.matriz, stock=stock, costo_promedio=costo)
        return p

    def stock(self, p, empresa=None):
        return ProductoEmpresa.objects.get(producto=p, empresa=empresa or self.matriz).stock

    def entrar(self, usuario, empresa):
        self.client.force_login(usuario)
        s = self.client.session
        s['empresa_activa_id'] = empresa.pk
        s.save()

    def linea(self, conteo, p):
        return conteo.lineas.get(producto=p)

    def contar(self, conteo, **por_codigo):
        mapa = {'p1': self.p1, 'p2': self.p2, 'p3': self.p3}
        services.registrar_cantidades(
            conteo, self.matriz, {self.linea(conteo, mapa[k]).pk: v for k, v in por_codigo.items()})

    # --- servicio ---
    def test_ajuste_que_baja_el_stock(self):
        c = services.iniciar_conteo(self.matriz, self.dueno)
        self.contar(c, p1=18)
        services.aprobar_conteo(c, self.dueno, self.matriz)
        self.assertEqual(self.stock(self.p1), 18)
        l = self.linea(c, self.p1)
        self.assertEqual(l.diferencia, -2)
        self.assertEqual(str(l.valor_diferencia), '-2000.00')
        self.assertEqual(l.cuenta_destino, ConteoFisicoLinea.CUENTA_FALTANTE)

    def test_ajuste_que_sube_el_stock(self):
        c = services.iniciar_conteo(self.matriz, self.dueno)
        self.contar(c, p2=8)
        services.aprobar_conteo(c, self.dueno, self.matriz)
        self.assertEqual(self.stock(self.p2), 8)
        self.assertEqual(self.linea(c, self.p2).cuenta_destino, ConteoFisicoLinea.CUENTA_SOBRANTE)

    def test_no_contados_quedan_igual_y_costo_no_cambia(self):
        c = services.iniciar_conteo(self.matriz, self.dueno)
        self.contar(c, p1=18)
        services.aprobar_conteo(c, self.dueno, self.matriz)
        self.assertEqual(self.stock(self.p2), 5)
        self.assertEqual(self.stock(self.p3), 7)
        pe = ProductoEmpresa.objects.get(producto=self.p1, empresa=self.matriz)
        self.assertEqual(str(pe.costo_promedio), '1000.00')

    def test_doble_aprobacion_no_ajusta_dos_veces(self):
        c = services.iniciar_conteo(self.matriz, self.dueno)
        self.contar(c, p1=18)
        services.aprobar_conteo(c, self.dueno, self.matriz)
        with self.assertRaises(ValueError):
            services.aprobar_conteo(c, self.dueno, self.matriz)
        self.assertEqual(self.stock(self.p1), 18)

    def test_stock_real_no_cambia_mientras_esta_abierto(self):
        c = services.iniciar_conteo(self.matriz, self.dueno)
        self.contar(c, p1=1, p2=99)
        self.assertEqual(self.stock(self.p1), 20)
        self.assertEqual(self.stock(self.p2), 5)
        services.cancelar_conteo(c, self.dueno, self.matriz)
        self.assertEqual(self.stock(self.p1), 20)
        self.assertEqual(c.__class__.objects.get(pk=c.pk).estado, E.CANCELADO)

    def test_cantidades_invalidas(self):
        c = services.iniciar_conteo(self.matriz, self.dueno)
        l = self.linea(c, self.p1)
        for malo in ('-1', 'abc', '1.5'):
            with self.assertRaises(ValueError):
                services.registrar_cantidades(c, self.matriz, {l.pk: malo})
        l.refresh_from_db()
        self.assertIsNone(l.cantidad_contada)

    def test_un_solo_conteo_abierto_por_empresa(self):
        services.iniciar_conteo(self.matriz, self.dueno)
        with self.assertRaises(ValueError):
            services.iniciar_conteo(self.matriz, self.dueno)

    def test_por_categoria_solo_incluye_esa_categoria(self):
        c = services.iniciar_conteo(self.matriz, self.dueno, categoria=self.cat2)
        self.assertEqual([l.producto for l in c.lineas.all()], [self.p3])

    def test_recontar(self):
        c = services.iniciar_conteo(self.matriz, self.dueno)
        self.contar(c, p1=18, p2=5)
        self.assertEqual(services.marcar_recontar(c, self.matriz), 1)  # solo p1 tiene diferencia
        l = self.linea(c, self.p1)
        self.assertTrue(l.en_reconteo)
        self.assertIsNone(l.cantidad_contada)
        self.assertEqual(l.cantidad_anterior, 18)
        with self.assertRaises(ValueError):  # reconteo pendiente impide aprobar
            services.aprobar_conteo(c, self.dueno, self.matriz)
        self.contar(c, p1=19)
        services.aprobar_conteo(c, self.dueno, self.matriz)
        self.assertEqual(self.stock(self.p1), 19)

    def test_aprobar_rechaza_si_el_stock_cambio_durante_el_conteo(self):
        c = services.iniciar_conteo(self.matriz, self.dueno)
        self.contar(c, p1=18)
        ProductoEmpresa.objects.filter(producto=self.p1, empresa=self.matriz).update(stock=15)
        with self.assertRaises(ValueError):
            services.aprobar_conteo(c, self.dueno, self.matriz)
        self.assertEqual(self.stock(self.p1), 15)
        self.assertEqual(ConteoFisico.objects.get(pk=c.pk).estado, E.ABIERTO)

    def test_aprobar_sin_contar_nada_falla(self):
        c = services.iniciar_conteo(self.matriz, self.dueno)
        with self.assertRaises(ValueError):
            services.aprobar_conteo(c, self.dueno, self.matriz)

    # --- vistas / permisos ---
    def test_otra_empresa_no_ve_el_conteo(self):
        c = services.iniciar_conteo(self.matriz, self.dueno)
        # el admin de otra empresa (su propio grupo) puede contar lo suyo, pero el conteo ajeno es 404
        self.entrar(self.admin_ajena, self.ajena)
        self.assertEqual(self.client.get(reverse('inventory:conteo_detail', args=[c.pk])).status_code, 404)
        self.entrar(self.dueno, self.matriz)
        self.assertEqual(self.client.get(reverse('inventory:conteo_detail', args=[c.pk])).status_code, 200)
        ajeno = ConteoFisico.objects.create(empresa=self.ajena, creado_por=self.admin_ajena)
        self.assertEqual(self.client.get(reverse('inventory:conteo_detail', args=[ajeno.pk])).status_code, 404)
        r = self.client.post(reverse('inventory:conteo_aprobar', args=[ajeno.pk]))
        self.assertEqual(r.status_code, 404)

    def test_roles_sin_permiso(self):
        for usuario in (self.bodega, self.vendedor, self.admin_bogota):
            self.entrar(usuario, usuario.empresa)
            self.assertEqual(self.client.get(reverse('inventory:conteo_list')).status_code, 403, usuario.username)
            r = self.client.post(reverse('inventory:conteo_iniciar'), {'alcance': 'general'})
            self.assertEqual(r.status_code, 403, usuario.username)
        self.assertFalse(ConteoFisico.objects.exists())

    def test_dueno_cuenta_la_sucursal_y_solo_ella_se_bloquea(self):
        self.entrar(self.dueno, self.bogota)
        pb = Product.objects.create(empresa=self.bogota, codigo='B1', nombre='Prod B', categoria=Category.objects.create(empresa=self.bogota, nombre='C'))
        ProductoEmpresa.objects.create(producto=pb, empresa=self.bogota, stock=3)
        r = self.client.post(reverse('inventory:conteo_iniciar'), {'alcance': 'general'})
        self.assertEqual(r.status_code, 302)
        c = ConteoFisico.objects.get()
        self.assertEqual(c.empresa, self.bogota)
        self.assertIsNotNone(services.conteo_abierto(self.bogota))
        self.assertIsNone(services.conteo_abierto(self.matriz))

    def test_acciones_solo_por_post(self):
        c = services.iniciar_conteo(self.matriz, self.dueno)
        self.entrar(self.dueno, self.matriz)
        for nombre in ('conteo_guardar', 'conteo_recontar', 'conteo_aprobar', 'conteo_cancelar'):
            self.assertEqual(self.client.get(reverse(f'inventory:{nombre}', args=[c.pk])).status_code, 405, nombre)

    def test_flujo_por_vistas_y_pdf(self):
        self.entrar(self.dueno, self.matriz)
        self.client.post(reverse('inventory:conteo_iniciar'), {'alcance': 'general'})
        c = ConteoFisico.objects.get()
        l = self.linea(c, self.p1)
        self.client.post(reverse('inventory:conteo_guardar', args=[c.pk]), {f'cant_{l.pk}': '18'})
        pdf = self.client.get(reverse('inventory:conteo_pdf', args=[c.pk]))
        self.assertEqual(pdf['Content-Type'], 'application/pdf')
        self.client.post(reverse('inventory:conteo_aprobar', args=[c.pk]))
        self.assertEqual(self.stock(self.p1), 18)
        pdf = self.client.get(reverse('inventory:conteo_pdf', args=[c.pk]))
        self.assertTrue(pdf.content.startswith(b'%PDF'))
        self.assertEqual(self.client.get(reverse('inventory:conteo_historial')).status_code, 200)

    # --- bloqueo de facturación ---
    def test_bloquea_facturar_con_conteo_abierto_y_libera_al_cerrar(self):
        c = services.iniciar_conteo(self.matriz, self.dueno)
        self.entrar(self.vendedor, self.matriz)
        r = self.client.get(reverse('sales:sale_create'), follow=True)
        self.assertRedirects(r, reverse('sales:sale_list'))
        self.assertContains(r, 'conteo de inventario')
        r = self.client.post(reverse('sales:sale_create'), {'producto_id': [self.p1.pk], 'cantidad': ['1']})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(self.stock(self.p1), 20)
        services.cancelar_conteo(c, self.dueno, self.matriz)
        r = self.client.get(reverse('sales:sale_create'))
        self.assertEqual(r.status_code, 200)  # ya no redirige (sin caja abierta muestra el aviso de caja)

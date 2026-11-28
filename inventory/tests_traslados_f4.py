"""
Pruebas de la Fase 4 de sucursales: traslados manuales de varias líneas
(lotes), entre cualquier empresa del grupo, e historial con filtros.
"""

from datetime import date, timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from inventory import services
from inventory.models import Category, Product, ProductoEmpresa, TransferenciaInventario
from platform_admin.models import EmpresaModulo, Modulo
from tenants.models import Empresa

CustomUser = get_user_model()
E = TransferenciaInventario.Estado


class TrasladosManualesTests(TestCase):

    def setUp(self):
        self.matriz = Empresa.objects.create(nombre_comercial='Matriz', nit='900700700-1', es_principal=True)
        self.bogota = Empresa.objects.create(nombre_comercial='Bogota', nit='900700700-2', empresa_principal=self.matriz)
        self.cali = Empresa.objects.create(nombre_comercial='Cali', nit='900700700-3', empresa_principal=self.matriz)
        self.ajena = Empresa.objects.create(nombre_comercial='Ajena', nit='900800800-1')

        modulo, _ = Modulo.objects.get_or_create(codigo='inventario', defaults={'nombre': 'Inventario'})
        for e in (self.matriz, self.bogota, self.cali, self.ajena):
            EmpresaModulo.objects.get_or_create(empresa=e, modulo=modulo, defaults={'activo': True})

        mk = lambda u, r, e: CustomUser.objects.create_user(
            username=u, password='x', role=r, empresa=e, email=f'{u}@x.com')
        self.dueno = mk('dueno', 'admin', self.matriz)
        self.bodega_bogota = mk('bodega', 'inventario', self.bogota)
        self.vendedor_bogota = mk('vend', 'vendedor', self.bogota)
        self.admin_cali = mk('admcali', 'admin', self.cali)

        cat = Category.objects.create(empresa=self.matriz, nombre='General')
        self.mouse = Product.objects.create(
            empresa=self.matriz, codigo='M1', nombre='Mouse', categoria=cat, precio_compra=1000, precio_venta=2000)
        self.teclado = Product.objects.create(
            empresa=self.matriz, codigo='T1', nombre='Teclado', categoria=cat, precio_compra=5000, precio_venta=9000)
        for p in (self.mouse, self.teclado):
            ProductoEmpresa.objects.create(producto=p, empresa=self.matriz, stock=10, costo_promedio=1000)
            ProductoEmpresa.objects.create(producto=p, empresa=self.bogota, stock=6, costo_promedio=1000)
            ProductoEmpresa.objects.create(producto=p, empresa=self.cali, stock=0)

    def stock(self, producto, empresa):
        return ProductoEmpresa.objects.get(producto=producto, empresa=empresa).stock

    def entrar(self, usuario, empresa):
        self.client.force_login(usuario)
        s = self.client.session
        s['empresa_activa_id'] = empresa.pk
        s.save()

    def enviar(self, origen, destino, lineas, usuario=None):
        return services.solicitar_traslado_multiple(origen, destino, lineas, usuario or self.dueno)

    # --- servicio: grupo ---
    def test_sucursal_a_matriz_y_sucursal_a_sucursal(self):
        t1 = services.solicitar_traslado(self.mouse, self.bogota, self.matriz, 2, self.bodega_bogota)
        t2 = services.solicitar_traslado(self.mouse, self.bogota, self.cali, 3, self.bodega_bogota)
        self.assertEqual(self.stock(self.mouse, self.bogota), 1)
        services.confirmar_recepcion(t1, self.dueno, self.matriz)
        services.confirmar_recepcion(t2, self.admin_cali, self.cali)
        self.assertEqual(self.stock(self.mouse, self.matriz), 12)
        self.assertEqual(self.stock(self.mouse, self.cali), 3)

    def test_no_se_traslada_a_otro_grupo(self):
        with self.assertRaises(ValueError):
            services.solicitar_traslado(self.mouse, self.matriz, self.ajena, 1, self.dueno)
        self.assertEqual(self.stock(self.mouse, self.matriz), 10)

    # --- servicio: lotes ---
    def test_multiple_comparte_lote_y_descuenta_cada_linea(self):
        ts = self.enviar(self.matriz, self.bogota, [(self.mouse, 4), (self.teclado, 2)])
        self.assertEqual(len(ts), 2)
        self.assertEqual(len({t.lote for t in ts}), 1)
        self.assertIsNotNone(ts[0].lote)
        self.assertEqual(self.stock(self.mouse, self.matriz), 6)
        self.assertEqual(self.stock(self.teclado, self.matriz), 8)

    def test_multiple_es_todo_o_nada(self):
        with self.assertRaises(ValueError):
            self.enviar(self.matriz, self.bogota, [(self.mouse, 4), (self.teclado, 99)])
        self.assertEqual(self.stock(self.mouse, self.matriz), 10)   # la 1.ª línea se revirtió
        self.assertFalse(TransferenciaInventario.objects.exists())

    def test_multiple_suma_lineas_repetidas(self):
        ts = self.enviar(self.matriz, self.bogota, [(self.mouse, 2), (self.mouse, 3)])
        self.assertEqual(len(ts), 1)
        self.assertEqual(ts[0].cantidad, 5)

    def test_multiple_sin_lineas_falla(self):
        with self.assertRaises(ValueError):
            self.enviar(self.matriz, self.bogota, [])

    def test_confirmar_lote_recibe_todas_y_no_se_repite(self):
        ts = self.enviar(self.matriz, self.bogota, [(self.mouse, 4), (self.teclado, 2)])
        services.confirmar_lote(ts[0].lote, self.bodega_bogota, self.bogota)
        self.assertEqual(self.stock(self.mouse, self.bogota), 10)
        self.assertEqual(self.stock(self.teclado, self.bogota), 8)
        with self.assertRaises(ValueError):
            services.confirmar_lote(ts[0].lote, self.bodega_bogota, self.bogota)
        self.assertEqual(self.stock(self.mouse, self.bogota), 10)

    def test_confirmar_lote_solo_procesa_lo_que_sigue_pendiente(self):
        ts = self.enviar(self.matriz, self.bogota, [(self.mouse, 4), (self.teclado, 2)])
        services.rechazar_recepcion(ts[0], self.bodega_bogota, self.bogota, 'Sobra')
        services.confirmar_lote(ts[0].lote, self.bodega_bogota, self.bogota)
        self.assertEqual(self.stock(self.mouse, self.bogota), 6)      # la rechazada no entra
        self.assertEqual(self.stock(self.teclado, self.bogota), 8)

    def test_rechazar_lote_exige_motivo_y_devuelve_stock(self):
        ts = self.enviar(self.matriz, self.bogota, [(self.mouse, 4), (self.teclado, 2)])
        with self.assertRaises(ValueError):
            services.rechazar_lote(ts[0].lote, self.bodega_bogota, self.bogota, '')
        services.rechazar_lote(ts[0].lote, self.bodega_bogota, self.bogota, 'No lo pedí')
        self.assertEqual(self.stock(self.mouse, self.matriz), 10)
        self.assertEqual(self.stock(self.teclado, self.matriz), 10)
        self.assertFalse(TransferenciaInventario.objects.filter(estado=E.PENDIENTE).exists())

    def test_cancelar_lote_solo_el_origen(self):
        ts = self.enviar(self.matriz, self.bogota, [(self.mouse, 4), (self.teclado, 2)])
        with self.assertRaises(ValueError):
            services.cancelar_lote(ts[0].lote, self.bodega_bogota, self.bogota)   # destino no puede
        services.cancelar_lote(ts[0].lote, self.dueno, self.matriz, 'Error')
        self.assertEqual(self.stock(self.mouse, self.matriz), 10)

    def test_otra_empresa_no_puede_tocar_el_lote(self):
        ts = self.enviar(self.matriz, self.bogota, [(self.mouse, 4), (self.teclado, 2)])
        with self.assertRaises(ValueError):
            services.confirmar_lote(ts[0].lote, self.admin_cali, self.cali)
        self.assertEqual(self.stock(self.mouse, self.cali), 0)
        self.assertTrue(TransferenciaInventario.objects.filter(estado=E.PENDIENTE).count() == 2)

    # --- vistas ---
    def test_vista_crea_lote_de_varias_lineas(self):
        self.entrar(self.dueno, self.matriz)
        resp = self.client.post(reverse('inventory:traslado_create'), {
            'destino': self.bogota.pk, 'observaciones': 'Reposición',
            'linea_producto': [self.mouse.pk, self.teclado.pk], 'linea_cantidad': [3, 2],
        })
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(TransferenciaInventario.objects.filter(estado=E.PENDIENTE).count(), 2)
        self.assertEqual(TransferenciaInventario.objects.values('lote').distinct().count(), 1)

    def test_vista_error_conserva_las_lineas_escritas(self):
        self.entrar(self.dueno, self.matriz)
        resp = self.client.post(reverse('inventory:traslado_create'), {
            'destino': self.bogota.pk,
            'linea_producto': [self.mouse.pk, self.teclado.pk], 'linea_cantidad': [3, 99],
        })
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'datosTraslado')
        self.assertEqual(resp.context['datos_js']['lineas'][1]['cantidad'], '99')
        self.assertFalse(TransferenciaInventario.objects.exists())
        self.assertEqual(self.stock(self.mouse, self.matriz), 10)

    def test_vista_rechaza_destino_de_otro_grupo(self):
        self.entrar(self.dueno, self.matriz)
        self.client.post(reverse('inventory:traslado_create'), {
            'destino': self.ajena.pk, 'linea_producto': [self.mouse.pk], 'linea_cantidad': [1],
        })
        self.assertFalse(TransferenciaInventario.objects.exists())

    def test_vista_rechaza_producto_que_no_esta_en_mi_inventario(self):
        self.entrar(self.bodega_bogota, self.bogota)
        ProductoEmpresa.objects.filter(producto=self.mouse, empresa=self.bogota).update(stock=0)
        self.client.post(reverse('inventory:traslado_create'), {
            'destino': self.matriz.pk, 'linea_producto': [self.mouse.pk], 'linea_cantidad': [1],
        })
        self.assertFalse(TransferenciaInventario.objects.exists())

    def test_bodega_de_sucursal_envia_a_la_matriz_pero_vendedor_no(self):
        self.entrar(self.bodega_bogota, self.bogota)
        resp = self.client.post(reverse('inventory:traslado_create'), {
            'destino': self.matriz.pk, 'linea_producto': [self.mouse.pk], 'linea_cantidad': [2],
        })
        self.assertEqual(resp.status_code, 302)
        t = TransferenciaInventario.objects.get()
        self.assertEqual((t.empresa_origen, t.empresa_destino), (self.bogota, self.matriz))
        self.entrar(self.vendedor_bogota, self.bogota)
        self.assertEqual(self.client.get(reverse('inventory:traslado_create')).status_code, 403)

    def test_lotes_en_la_bandeja_y_confirmar_todo_por_vista(self):
        ts = self.enviar(self.matriz, self.bogota, [(self.mouse, 4), (self.teclado, 2)])
        lote = ts[0].lote
        self.entrar(self.bodega_bogota, self.bogota)
        resp = self.client.get(reverse('inventory:traslado_list'))
        self.assertContains(resp, 'Confirmar todo')
        self.assertContains(resp, ts[0].lote_corto)
        self.client.post(reverse('inventory:lote_confirmar', args=[lote]))
        self.assertEqual(self.stock(self.mouse, self.bogota), 10)
        self.assertEqual(self.stock(self.teclado, self.bogota), 8)

    def test_cancelar_lote_por_vista_desde_enviados(self):
        ts = self.enviar(self.matriz, self.bogota, [(self.mouse, 4), (self.teclado, 2)])
        self.entrar(self.dueno, self.matriz)
        resp = self.client.get(reverse('inventory:traslado_list') + '?vista=enviados')
        self.assertContains(resp, 'Cancelar lote')
        self.client.post(reverse('inventory:lote_cancelar', args=[ts[0].lote]), {'motivo': 'Error'})
        self.assertEqual(self.stock(self.mouse, self.matriz), 10)

    def test_lote_por_get_no_hace_nada(self):
        ts = self.enviar(self.matriz, self.bogota, [(self.mouse, 4), (self.teclado, 2)])
        self.entrar(self.bodega_bogota, self.bogota)
        self.assertEqual(self.client.get(reverse('inventory:lote_confirmar', args=[ts[0].lote])).status_code, 405)

    # --- historial con filtros ---
    def test_filtros_del_historial(self):
        self.enviar(self.matriz, self.bogota, [(self.mouse, 1)])
        self.enviar(self.matriz, self.cali, [(self.teclado, 1)])
        t_cancel = self.enviar(self.matriz, self.bogota, [(self.teclado, 1)])[0]
        services.cancelar_traslado(t_cancel, self.dueno, self.matriz)
        self.entrar(self.dueno, self.matriz)
        url = reverse('inventory:traslado_list') + '?vista=todos'

        def filas(extra=''):
            return list(self.client.get(url + extra).context['pagina'])

        self.assertEqual(len(filas()), 3)
        self.assertEqual(len(filas('&q=mouse')), 1)
        self.assertEqual(len(filas('&q=T1')), 2)                       # por código
        self.assertEqual(len(filas(f'&empresa={self.cali.pk}')), 1)
        self.assertEqual(len(filas(f'&estado={E.CANCELADA}')), 1)
        manana = (date.today() + timedelta(days=2)).isoformat()
        self.assertEqual(len(filas(f'&desde={manana}')), 0)
        self.assertEqual(len(filas(f'&hasta={manana}')), 3)
        self.assertEqual(len(filas('&desde=basura')), 3)               # fecha inválida se ignora

    def test_historial_no_muestra_traslados_de_otras_empresas(self):
        self.enviar(self.matriz, self.bogota, [(self.mouse, 1)])
        self.entrar(self.admin_cali, self.cali)
        resp = self.client.get(reverse('inventory:traslado_list') + '?vista=todos')
        self.assertEqual(len(list(resp.context['pagina'])), 0)

from datetime import datetime, timezone
from decimal import Decimal
from io import BytesIO
from urllib.parse import parse_qs
from unittest.mock import patch
from uuid import uuid4

from django.contrib.messages import get_messages
from django.urls import reverse
from openpyxl import load_workbook

from inventory import kardex
from inventory.models import Product
from inventory.tests_kardex import BaseKardex
from platform_admin.models import EmpresaModulo, Modulo
from sales.models import Sale

from .consumo_venta import movimientos_receta
from .models import ConfiguracionConsumo, ConsumoRecetaPOS, DescuentoPorReceta, PoliticaStockReceta
from .recetas import publicar_receta


class ConsumoRecetaVentaTests(BaseKardex):
    def setUp(self):
        self.enterContext(patch('django.utils.timezone.now', return_value=datetime(2026, 7, 14, 15, tzinfo=timezone.utc)))
        super().setUp()
        modulo, _ = Modulo.objects.get_or_create(codigo='gastronomia', defaults={'nombre': 'Gastronomía'})
        EmpresaModulo.objects.update_or_create(empresa=self.matriz, modulo=modulo, defaults={'activo': True})
        self.config = ConfiguracionConsumo.objects.create(empresa=self.matriz, politica=PoliticaStockReceta.BLOQUEAR)
        self.plato = self.nuevo_plato('REC-POS')

    def nuevo_plato(self, codigo):
        producto = Product.objects.create(
            empresa=self.matriz, categoria=self.producto.categoria, nombre=codigo, codigo=codigo,
            inventariable=False,
        )
        return producto.para_empresa(self.matriz)

    def publicar(self, plato, ingrediente, cantidad=2, merma=0):
        return publicar_receta(self.matriz, self.dueno, plato.pk, [
            {'ingrediente': ingrediente, 'cantidad': Decimal(cantidad),
             'unidad': ingrediente.producto.unidad_medida, 'merma': Decimal(merma)},
        ], porciones=1, minutos=0, instrucciones='')

    def pos(self, cantidad=3, token=None, confirmar=False):
        datos = {
            'origen': 'pos', 'cliente': self.cliente.pk, 'descuento_porcentaje': '0',
            'producto_id': [self.plato.producto_id], 'cantidad': [str(cantidad)],
            'precio_unitario': ['6000'], 'descuento_item': ['0'],
            'pago_metodo': [self.efectivo.pk], 'pago_valor': [str(cantidad * 6000)],
            'token_receta_pos': token or uuid4().hex,
        }
        if confirmar:
            datos['confirmar_stock_receta'] = 'on'
        return self.client.post(reverse('sales:sale_create'), datos)

    def test_modo_directo_predeterminado_conserva_stock(self):
        self.publicar(self.plato, self.pe())
        self.pos()
        self.assertEqual(Sale.objects.count(), 1)
        self.assertEqual(self.pe().stock, 10)
        self.assertFalse(ConsumoRecetaPOS.objects.exists())

    def test_consumo_con_merma_anidada_idempotencia_y_anulacion(self):
        mitad = self.nuevo_plato('SUBRECETA')
        self.publicar(mitad, self.pe(), cantidad=2, merma=20)
        version = self.publicar(self.plato, mitad)
        DescuentoPorReceta.objects.create(producto_empresa=self.plato)
        token = uuid4().hex
        respuesta = self.pos(cantidad=2, token=token)
        self.assertTrue(Sale.objects.exists(), [str(mensaje) for mensaje in get_messages(respuesta.wsgi_request)])
        self.pos(cantidad=2, token=token)
        venta = Sale.objects.get()
        item = venta.items.get()
        movimiento = movimientos_receta(venta).get()
        self.assertEqual(movimiento.cantidad, Decimal('-10'))
        self.assertEqual(item.consumo_receta.version, version)
        self.assertEqual(item.precio_compra, Decimal('5000'))
        self.assertEqual(self.pe().stock, 0)
        self.assertEqual(movimiento.bodega.existencias.get(producto=self.producto).stock, 0)
        self.assertEqual(kardex.construir(self.matriz, self.producto).filas[-1].tipo, 'consumo_receta')
        self.assertEqual(self.stock(self.sucursal), 5)
        self.publicar(self.plato, self.pe(), cantidad=1)
        url = reverse('sales:sale_void', args=[venta.pk])
        for _ in range(2):
            self.client.post(url, {'motivo': 'Anulación de prueba', 'confirmar': 'on'})
        self.assertEqual(self.pe().stock, 10)
        kx = kardex.construir(self.matriz, self.producto)
        self.assertEqual(kx.filas[-1].tipo, 'reversa_receta')
        self.assertEqual(kx.cierre_unidades, self.pe().stock)

    def test_reporte_exporta_los_filtros_aplicados_y_rechaza_fechas_invalidas(self):
        self.publicar(self.plato, self.pe())
        DescuentoPorReceta.objects.create(producto_empresa=self.plato)
        self.pos(cantidad=2)
        movimiento = movimientos_receta(Sale.objects.get()).get()
        url = reverse('gastronomia:consumo_teorico')
        respuesta = self.client.get(url, {
            'bodega': movimiento.bodega_id, 'desde': '2026-07-14', 'hasta': '2026-07-14',
        })
        self.assertContains(respuesta, movimiento.producto.nombre)
        self.assertEqual(respuesta.context['filas'][0]['unidades'], -4)
        exportacion = self.client.get(url, parse_qs(respuesta.context['exportacion']))
        libro = load_workbook(BytesIO(exportacion.content), read_only=True, data_only=True)
        self.addCleanup(libro.close)
        filas = list(libro.active.values)
        self.assertEqual(len(filas), 2)
        self.assertEqual(filas[1][-1], -4)

        invalida = self.client.get(url, {
            'desde': '2026-07-15', 'hasta': '2026-07-14', 'exportar': 'xlsx',
        })
        self.assertContains(invalida, 'La fecha final debe ser posterior o igual a la inicial.')
        self.assertFalse(invalida.context['filas'])
        self.assertNotContains(invalida, 'Exportar Excel')

    def test_faltantes_segun_politica(self):
        self.publicar(self.plato, self.pe())
        DescuentoPorReceta.objects.create(producto_empresa=self.plato)
        self.pos(cantidad=6)
        self.assertFalse(Sale.objects.exists())
        self.config.politica = PoliticaStockReceta.CONFIRMAR
        self.config.save(update_fields=['politica'])
        self.assertContains(self.pos(cantidad=6), 'Confirmo registrar')
        self.assertFalse(Sale.objects.exists())
        self.pos(cantidad=6, confirmar=True)
        self.assertEqual(self.pe().stock, -2)
        self.assertEqual(movimientos_receta(Sale.objects.get()).get().bodega_stock_posterior, -2)

    def test_permitir_alerta_predeterminada(self):
        self.config.delete()
        self.publicar(self.plato, self.pe())
        DescuentoPorReceta.objects.create(producto_empresa=self.plato)
        self.pos(cantidad=6)
        self.assertEqual(self.pe().stock, -2)

    def test_nota_credito_reintegra_solo_con_autorizacion_explicita(self):
        from sales.notas import crear_nota_credito

        self.publicar(self.plato, self.pe())
        DescuentoPorReceta.objects.create(producto_empresa=self.plato)
        self.pos(cantidad=3)
        venta = Sale.objects.get()
        item = venta.items.get()
        crear_nota_credito(venta, self.dueno, {item.pk: 1}, 'devolucion', 'Sin reintegro de ingredientes',
                          metodo=self.efectivo)
        self.assertEqual(self.pe().stock, 4)
        token = uuid4().hex
        for _ in range(2):
            crear_nota_credito(venta, self.dueno, {item.pk: 1}, 'devolucion', 'Reintegro autorizado',
                              metodo=self.efectivo, reingresa_receta=True, token=token)
        self.assertEqual(self.pe().stock, 6)

    def test_simulacion_y_activacion_solo_en_empresa_activa(self):
        url = reverse('gastronomia:ficha_consumo', args=[self.plato.pk])
        datos = {'modo': 'receta', 'politica': 'bloquear'}
        self.assertContains(self.client.post(url, datos), 'Publica una receta vigente')
        self.publicar(self.plato, self.pe())
        self.assertRedirects(self.client.post(url, datos), url)
        self.assertContains(self.client.get(url, {'cantidad': 6}), 'Falta 2')
        self.assertEqual(self.pe().stock, 10)
        ajeno = self.prod_ajeno.para_empresa(self.ajena)
        self.assertEqual(self.client.get(reverse('gastronomia:ficha_consumo', args=[ajeno.pk])).status_code, 404)

    def test_politica_y_movimiento_respetan_bodega_explicitamente_configurada(self):
        from inventory.bodegas import crear_bodega, principal_de
        from inventory.models import ExistenciaBodega

        principal = principal_de(self.matriz)
        otra = crear_bodega(self.matriz, self.dueno, 'Cocina')
        self.config.bodega = otra
        self.config.save(update_fields=['bodega'])
        self.publicar(self.plato, self.pe())
        DescuentoPorReceta.objects.create(producto_empresa=self.plato)
        self.pos(cantidad=1)
        self.assertFalse(Sale.objects.exists())
        self.config.politica = PoliticaStockReceta.ALERTA
        self.config.save(update_fields=['politica'])
        self.pos(cantidad=1)
        venta = Sale.objects.get()
        self.assertEqual(movimientos_receta(venta).get().bodega, otra)
        self.assertEqual(ExistenciaBodega.objects.get(bodega=otra, producto=self.producto).stock, -2)
        self.assertEqual(ExistenciaBodega.objects.get(bodega=principal, producto=self.producto).stock, 10)

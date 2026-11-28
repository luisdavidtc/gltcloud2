from decimal import Decimal

from django.urls import reverse

from .models import ConfiguracionInventario
from .tests_bodegas import BodegaBase


class ConsecutivosInventarioTests(BodegaBase):
    def test_configura_los_documentos_reales_sin_cambiar_los_anteriores(self):
        anterior, _ = self.ajustar('aumento', 1, 'sobrante')
        self.entrar(self.dueno)
        url = reverse('inventory:configuracion')
        pagina = self.client.get(url)
        self.assertContains(pagina, 'Consecutivos de inventario')
        self.assertEqual(pagina.context['form'].initial, {'ajuste': 2, 'traslado': 1})

        self.assertRedirects(self.client.post(url, {'ajuste': 50, 'traslado': 80}), url)
        ajuste, _ = self.ajustar('aumento', 1, 'sobrante')
        traslado, _ = self.mover(self.principal, self.secundaria, 1)
        self.assertEqual((ajuste.numero, traslado.numero), (50, 80))
        anterior.refresh_from_db()
        self.assertEqual(anterior.numero, 1)

        pagina = self.client.post(url, {'ajuste': 49, 'traslado': 81})
        self.assertContains(pagina, 'El consecutivo no puede retroceder.')
        ajuste, _ = self.ajustar('aumento', 1, 'sobrante')
        self.assertEqual(ajuste.numero, 51)

        self.entrar(self.admin_ajena)
        self.assertEqual(self.client.get(url).context['form'].initial, {'ajuste': 1, 'traslado': 1})

    def test_usuario_sin_privilegio_no_puede_configurar(self):
        self.entrar(self.bodega)
        url = reverse('inventory:configuracion')
        self.assertEqual(self.client.post(url, {'ajuste': 90, 'traslado': 90}).status_code, 302)
        self.assertFalse(ConfiguracionInventario.objects.exists())


    def test_resumen_cuenta_existencias_de_la_empresa_activa(self):
        pe = self.producto.para_empresa(self.matriz)
        pe.stock_minimo = pe.stock
        pe.costo_promedio = Decimal('123.45')
        pe.save(update_fields=['stock_minimo', 'costo_promedio'])
        self.entrar(self.dueno)
        url = reverse('inventory:configuracion')
        pagina = self.client.get(url)
        self.assertContains(pagina, 'Valor del inventario')
        self.assertEqual(pagina.context['resumen'], {
            'valor': Decimal('1234.50'), 'unidades': 10, 'productos': 1,
            'stock_bajo': 1, 'sin_costo': 0,
        })

        pe.activo = False
        pe.costo_promedio = Decimal('0')
        pe.save(update_fields=['activo', 'costo_promedio'])
        self.assertEqual(self.client.get(url).context['resumen'], {
            'valor': Decimal('0'), 'unidades': 10, 'productos': 0,
            'stock_bajo': 0, 'sin_costo': 1,
        })

        self.entrar(self.admin_ajena)
        self.assertEqual(self.client.get(url).context['resumen']['unidades'], 7)

from decimal import Decimal

from django.core.exceptions import ValidationError
from django.urls import reverse

from platform_admin.models import Modulo, EmpresaModulo
from tienda.tests import TiendaBase

from .models import VersionReceta
from .recetas import convertir


class RecetasTests(TiendaBase):
    def setUp(self):
        super().setUp()
        self.entrar(self.admin_a, self.a)
        EmpresaModulo.objects.create(empresa=self.a, modulo=Modulo.objects.get(codigo='gastronomia'))
        self.carne = self.pa_oculto
        self.carne.producto.unidad_medida = 'KG'
        self.carne.producto.save(update_fields=['unidad_medida'])
        self.carne.stock = Decimal('25')
        self.carne.costo_promedio = Decimal('20000')
        self.carne.save(update_fields=['stock', 'costo_promedio'])
        self.plato = self.pa_visible
        self.url = reverse('gastronomia:receta_nueva')

    def datos_receta(self, producto, ingrediente, cantidad='250', unidad='GR'):
        return {
            'producto': producto.pk, 'porciones': 1, 'minutos': 10, 'instrucciones': 'Preparar.',
            'form-TOTAL_FORMS': 1, 'form-INITIAL_FORMS': 0,
            'form-0-ingrediente': ingrediente.pk, 'form-0-cantidad': cantidad, 'form-0-unidad': unidad,
        }

    def test_conversion_costos_y_version_historica_sin_consumir_stock(self):
        self.assertContains(self.client.get(self.url), 'Guardar nueva versión')
        self.assertEqual(convertir(Decimal('25'), 'KG', 'GR') // Decimal('250'), 100)
        self.assertEqual(50 * convertir(Decimal('18'), 'GR', 'KG'), Decimal('0.9'))
        datos = self.datos_receta(self.plato, self.carne)
        self.assertEqual(self.client.post(self.url, datos).status_code, 302)
        primera = VersionReceta.objects.get(numero=1)
        self.assertEqual(primera.costo_porcion, Decimal('5000'))
        self.assertEqual(Decimal(primera.ingredientes[0]['cantidad_inventario']), Decimal('0.25'))
        self.carne.costo_promedio = Decimal('24000')
        self.carne.save(update_fields=['costo_promedio'])
        nueva_url = reverse('gastronomia:receta_version', args=[self.plato.pk])
        self.assertContains(self.client.get(nueva_url), 'Preparar.')
        self.assertEqual(self.client.post(nueva_url, datos).status_code, 302)
        self.assertEqual(VersionReceta.objects.get(numero=2).costo_porcion, Decimal('6000'))
        primera.refresh_from_db()
        self.assertEqual(primera.costo_porcion, Decimal('5000'))
        self.assertEqual(self.stock(self.carne), Decimal('25'))
        self.assertContains(self.client.get(reverse('gastronomia:recetas')), self.plato.producto.nombre)
        self.assertContains(self.client.get(reverse('gastronomia:receta_detalle', args=[primera.pk])), 'Versión 1')

    def test_ciclos_y_productos_ajenos_bloqueados(self):
        self.assertEqual(self.client.post(self.url, self.datos_receta(self.plato, self.carne)).status_code, 302)
        ciclo = self.client.post(self.url, self.datos_receta(self.carne, self.plato, '1', 'UND'))
        self.assertContains(ciclo, 'dependencia circular')
        ajeno = self.client.post(self.url, self.datos_receta(self.plato, self.pb_visible))
        self.assertContains(ajeno, 'opción válida')
        self.assertEqual(VersionReceta.objects.count(), 1)

    def test_densidad_explicita_para_masa_volumen(self):
        with self.assertRaises(ValidationError):
            convertir(Decimal('15'), 'ML', 'KG')
        self.assertEqual(convertir(Decimal('15'), 'ML', 'KG', Decimal('0.9')), Decimal('0.0135'))
        with self.assertRaises(ValidationError):
            convertir(Decimal('1'), 'UND', 'KG', Decimal('0.9'))

    def test_detalle_no_expuesto_a_otra_empresa_aun_con_modulo_activo(self):
        self.assertEqual(self.client.post(self.url, self.datos_receta(self.plato, self.carne)).status_code, 302)
        version = VersionReceta.objects.get()
        EmpresaModulo.objects.create(empresa=self.b, modulo=Modulo.objects.get(codigo='gastronomia'))
        self.entrar(self.admin_b, self.b)
        self.assertEqual(self.client.get(reverse('gastronomia:receta_detalle', args=[version.pk])).status_code, 404)

    def test_panel_busca_por_ingrediente_y_exporta_los_resultados(self):
        self.client.post(self.url, self.datos_receta(self.plato, self.carne))
        url = reverse('gastronomia:recetas')
        respuesta = self.client.get(url, {'q': self.carne.producto.nombre})
        self.assertContains(respuesta, self.plato.producto.nombre)
        self.assertContains(respuesta, 'Insumos por receta')
        csv = self.client.get(url, {'exportar': 'csv', 'q': self.carne.producto.nombre})
        self.assertEqual(csv['Content-Type'], 'text/csv; charset=utf-8')
        self.assertContains(csv, self.plato.producto.nombre)

    def test_resumen_decimal_con_merma_impuesto_y_sin_guardar(self):
        self.plato.precio_venta = Decimal('11900')
        self.plato.save(update_fields=['precio_venta'])
        self.plato.producto.tipo_iva_venta = 'gravado'
        self.plato.producto.impuesto_venta_porcentaje = Decimal('19')
        self.plato.producto.save(update_fields=['tipo_iva_venta', 'impuesto_venta_porcentaje'])
        datos = self.datos_receta(self.plato, self.carne, cantidad='240')
        datos.update({'form-0-merma': '20', 'margen': '40', 'rendimiento_bruto': '5', 'rendimiento_neto': '4.1'})
        resumen = self.client.post(f'{self.url}?resumen=1', datos)
        self.assertEqual(resumen.status_code, 200)
        cuerpo = resumen.json()
        self.assertEqual(cuerpo['total'], '6000.00')
        self.assertEqual(cuerpo['porcion'], '6000.00')
        self.assertEqual(cuerpo['rendimiento'], '82.00')
        self.assertEqual(cuerpo['food_cost'], '60.00')
        self.assertEqual(cuerpo['sugerido'], '11900.00')
        self.assertEqual(cuerpo['lineas']['0']['porcentaje'], '100.00')
        self.assertFalse(VersionReceta.objects.exists())
        self.assertEqual(self.stock(self.carne), Decimal('25'))
        self.assertEqual(self.client.post(self.url, datos).status_code, 302)
        self.assertEqual(VersionReceta.objects.get().costo_porcion, Decimal('6000.00'))

    def test_resumen_rechaza_insumo_de_otra_empresa(self):
        datos = self.datos_receta(self.plato, self.pb_visible)
        respuesta = self.client.post(f'{self.url}?resumen=1', datos)
        self.assertEqual(respuesta.status_code, 400)
        self.assertFalse(VersionReceta.objects.exists())

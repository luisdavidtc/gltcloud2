"""Fase 1 de Domicilios GLT: cobertura geográfica, lista de verificación y checkout con mapa."""
import json
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.urls import reverse
from django.test import SimpleTestCase

from tienda import domicilios_geo as geo, services
from tienda.domicilios_models import ConfiguracionDomicilios, Domiciliario, ZonaDomicilio
from tienda.domicilios_services import clave, preparacion, validar_entrega
from tienda.domicilios_views import ConfigForm, ZonaForm
from tienda.forms import CheckoutForm
from tienda.models import TiendaConfig
from tienda.tests import DomiciliosBase
from django.core.exceptions import ValidationError

CUADRO_BOGOTA = {'type': 'Polygon', 'coordinates': [[[-74.20, 4.60], [-74.00, 4.60], [-74.00, 4.80], [-74.20, 4.80], [-74.20, 4.60]]]}


class GeometriaTests(SimpleTestCase):
    def test_punto_en_poligono_con_hueco_y_multipoligono(self):
        con_hueco = {'type': 'Polygon', 'coordinates': [
            [[-74.2, 4.6], [-74.0, 4.6], [-74.0, 4.8], [-74.2, 4.8], [-74.2, 4.6]],
            [[-74.12, 4.68], [-74.08, 4.68], [-74.08, 4.72], [-74.12, 4.72], [-74.12, 4.68]],
        ]}
        self.assertTrue(geo.punto_en_geometria(4.62, -74.18, con_hueco))
        self.assertFalse(geo.punto_en_geometria(4.70, -74.10, con_hueco))
        multi = {'type': 'MultiPolygon', 'coordinates': [CUADRO_BOGOTA['coordinates']]}
        self.assertTrue(geo.punto_en_geometria(4.7, -74.1, multi))
        self.assertFalse(geo.punto_en_geometria(4.7, -73.5, multi))

    def test_normalizar_simplifica_y_rechaza_basura(self):
        import math
        circulo = {'type': 'Polygon', 'coordinates': [[
            [-74.1 + .1 * math.cos(t / 20000 * 2 * math.pi), 4.7 + .1 * math.sin(t / 20000 * 2 * math.pi)]
            for t in range(20001)]]}
        simple = geo.normalizar_geometria(circulo)
        self.assertLessEqual(len(simple['coordinates'][0]), geo.MAX_PUNTOS)
        self.assertTrue(geo.punto_en_geometria(4.7, -74.1, simple))
        self.assertFalse(geo.punto_en_geometria(4.9, -74.1, simple))
        for malo in (None, [], {'type': 'Point', 'coordinates': [0, 0]}, {'type': 'Polygon', 'coordinates': [[[0, 0]]]},
                     {'type': 'Polygon', 'coordinates': [[[500, 0], [1, 1], [2, 2], [500, 0]]]}):
            with self.assertRaises(ValueError):
                geo.normalizar_geometria(malo)

    def test_distancia_y_caja_de_colombia(self):
        self.assertAlmostEqual(geo.distancia_km(4.7, -74.1, 4.7, -74.0), 11.08, delta=.05)
        self.assertTrue(geo.en_colombia(4.7, -74.1))
        self.assertTrue(geo.en_colombia(12.54, -81.72))  # San Andrés
        self.assertFalse(geo.en_colombia(40.4168, -3.7038))
        self.assertFalse(geo.en_colombia(0, 0))


class CoberturaTests(DomiciliosBase):
    def setUp(self):
        super().setUp()
        self.config = ConfiguracionDomicilios.objects.create(
            empresa=self.a, activo=True, ciudad='Bogotá', direccion='CL 10', latitud=Decimal('4.7'), longitud=Decimal('-74.1'))
        self.datos_envio = dict(
            tipo_entrega='envio', ciudad_entrega='Bogotá', barrio_entrega='Chapinero', direccion_entrega='CL 60 10 20',
            notas_cliente='Portería', latitud_entrega='4.65', longitud_entrega='-74.06')

    def zona(self, barrio='', **extra):
        return ZonaDomicilio.objects.create(
            configuracion=self.config, ciudad='Bogotá', barrio=barrio, clave_ciudad=clave('Bogotá'),
            clave_barrio=clave(barrio), tarifa=extra.pop('tarifa', 3000), **extra)

    def errores(self, **cambios):
        with self.assertRaises(ValidationError) as ctx:
            validar_entrega(self.config, {**self.datos_envio, **cambios})
        return ctx.exception.message_dict

    def test_rechaza_coordenadas_fuera_de_colombia_aunque_el_barrio_exista(self):
        self.zona('Chapinero')
        self.assertIn('latitud_entrega', self.errores(latitud_entrega='40.4168', longitud_entrega='-3.7038'))
        self.assertIn('latitud_entrega', self.errores(latitud_entrega='0', longitud_entrega='0'))
        self.assertEqual(validar_entrega(self.config, self.datos_envio).barrio, 'Chapinero')

    def test_zona_con_limites_y_con_radio(self):
        self.zona('Chapinero', geometria=geo.normalizar_geometria(CUADRO_BOGOTA))
        self.assertTrue(validar_entrega(self.config, self.datos_envio))
        mensaje = self.errores(latitud_entrega='4.90', longitud_entrega='-74.06')['latitud_entrega'][0]
        self.assertIn('fuera de la zona', mensaje)
        ZonaDomicilio.objects.all().delete()
        self.zona('Chapinero', latitud=Decimal('4.65'), longitud=Decimal('-74.06'), radio_km=Decimal('3'))
        self.assertTrue(validar_entrega(self.config, self.datos_envio))
        self.assertIn('latitud_entrega', self.errores(latitud_entrega='4.70', longitud_entrega='-74.06'))

    def test_zona_sin_limites_usa_distancia_maxima_desde_el_local(self):
        self.zona('Chapinero')
        # El local está en 4.70,-74.10; el punto de entrega (4.65,-74.06) queda a ~7 km.
        self.config.radio_maximo_km = Decimal('10')
        self.config.save()
        self.assertTrue(validar_entrega(self.config, self.datos_envio))
        self.config.radio_maximo_km = Decimal('5')
        self.config.save()
        self.assertIn('más de 5 km', self.errores()['latitud_entrega'][0])
        self.assertIsNone(geo.fuera_de_cobertura(self.config.zonas.get(), self.config, 4.70, -74.11))

    def test_si_el_punto_sale_del_barrio_se_usa_la_zona_de_toda_la_ciudad(self):
        pequena = {'type': 'Polygon', 'coordinates': [[[-74.07, 4.64], [-74.05, 4.64], [-74.05, 4.66], [-74.07, 4.66], [-74.07, 4.64]]]}
        self.zona('Chapinero', geometria=pequena, tarifa=2000)
        self.zona('', tarifa=7000)
        dentro = validar_entrega(self.config, self.datos_envio)
        self.assertEqual(dentro.tarifa, 2000)
        fuera = validar_entrega(self.config, {**self.datos_envio, 'latitud_entrega': '4.72', 'longitud_entrega': '-74.12'})
        self.assertEqual(fuera.tarifa, 7000)

    def test_crear_pedido_guarda_la_tarifa_de_la_zona_que_cubre(self):
        self.zona('Chapinero', geometria=geo.normalizar_geometria(CUADRO_BOGOTA), tarifa=4500)
        pedido, _ = services.crear_pedido(self.a, {self.pa_visible.producto_id: 1}, self.datos(**self.datos_envio), clave='f1')
        self.assertEqual(pedido.tarifa_domicilio, 4500)
        with self.assertRaises(services.TiendaError):
            services.crear_pedido(self.a, {self.pa_visible.producto_id: 1},
                                  self.datos(**{**self.datos_envio, 'latitud_entrega': '40.4', 'longitud_entrega': '-3.7'}), clave='f2')
        self.assertEqual(self.stock(self.pa_visible), 2)


class ListaDeVerificacionTests(DomiciliosBase):
    def datos_config(self, **extra):
        base = dict(activo='on', ciudad='Bogotá', direccion='Calle 10 # 5-20', latitud='4.700000', longitud='-74.100000',
                    radio_maximo_km='30', condiciones='', accion='config')
        base.update(extra)
        return base

    def test_no_se_puede_activar_sin_zonas_domiciliario_y_local(self):
        cfg = ConfiguracionDomicilios.objects.create(empresa=self.a, ciudad='Bogotá', direccion='CL 10')
        form = ConfigForm(self.datos_config(latitud='', longitud=''), instance=cfg, empresa=self.a)
        self.assertFalse(form.is_valid())
        texto = ' '.join(form.non_field_errors())
        for esperado in ('Ubicación del local', 'zona de cobertura', 'domiciliario'):
            self.assertIn(esperado, texto)
        sin_activar = ConfigForm({k: v for k, v in self.datos_config().items() if k != 'activo'}, instance=cfg, empresa=self.a)
        self.assertTrue(sin_activar.is_valid(), sin_activar.errors)

    def test_se_activa_cuando_todo_esta_completo(self):
        cfg = ConfiguracionDomicilios.objects.create(empresa=self.a, ciudad='Bogotá', direccion='CL 10')
        ZonaDomicilio.objects.create(configuracion=cfg, ciudad='Bogotá', clave_ciudad='bogota', clave_barrio='')
        u = get_user_model().objects.create_user(username='rep', password='Prueba-2026-GLT!', role='domiciliario', empresa=self.a)
        Domiciliario.objects.create(empresa=self.a, usuario=u)
        self.assertTrue(all(p['ok'] for p in preparacion(self.a, cfg, local_con_coordenadas=True)))
        form = ConfigForm(self.datos_config(), instance=cfg, empresa=self.a)
        self.assertTrue(form.is_valid(), form.errors)

    def test_el_local_debe_estar_en_colombia(self):
        form = ConfigForm({k: v for k, v in self.datos_config(latitud='40.416800', longitud='-3.703800').items() if k != 'activo'},
                          empresa=self.a)
        self.assertFalse(form.is_valid())
        self.assertIn('Colombia', ' '.join(form.non_field_errors()))

    def test_panel_muestra_la_lista_y_no_depende_de_google_ni_unpkg(self):
        ConfiguracionDomicilios.objects.create(empresa=self.a, activo=True, ciudad='Bogotá', direccion='CL 10')
        self.entrar(self.admin_a, self.a)
        html = self.client.get(reverse('tienda:domicilios_panel')).content.decode()
        self.assertIn('Lista de verificación para activar', html)
        self.assertIn('activo pero incompleto', html)
        self.assertIn('vendor/leaflet/leaflet.js', html)
        self.assertNotIn('unpkg.com', html)
        self.assertNotIn('Google Maps', html)


class ZonaFormTests(DomiciliosBase):
    def setUp(self):
        super().setUp()
        self.config = ConfiguracionDomicilios.objects.create(empresa=self.a, ciudad='Bogotá', direccion='CL 10')

    def datos(self, **extra):
        base = dict(ciudad='Bogotá', barrio='Chapinero', tarifa='3000', activa='on')
        base.update(extra)
        return base

    def test_geometria_se_normaliza_y_se_guarda(self):
        form = ZonaForm(self.datos(geometria=json.dumps(CUADRO_BOGOTA)))
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.cleaned_data['geometria']['type'], 'Polygon')

    def test_geometria_invalida_y_radio_sin_centro(self):
        self.assertIn('geometria', ZonaForm(self.datos(geometria='{no es json')).errors)
        self.assertIn('radio_km', ZonaForm(self.datos(radio_km='3')).errors)
        self.assertIn('radio_km', ZonaForm(self.datos(latitud='4.65', longitud='-74.06')).errors)
        self.assertIn('radio_km', ZonaForm(self.datos(latitud='40.4', longitud='-3.7', radio_km='3')).errors)
        self.assertTrue(ZonaForm(self.datos(latitud='4.65', longitud='-74.06', radio_km='3')).is_valid())
        self.assertTrue(ZonaForm(self.datos()).is_valid())  # sin límites: aplica la distancia máxima

    def test_panel_guarda_zona_con_limites_y_la_edicion_conserva_el_json(self):
        self.entrar(self.admin_a, self.a)
        url = reverse('tienda:domicilios_panel')
        r = self.client.post(url, {**self.datos(geometria=json.dumps(CUADRO_BOGOTA)), 'accion': 'zona'})
        self.assertEqual(r.status_code, 302)
        zona = ZonaDomicilio.objects.get()
        self.assertEqual(zona.geometria['type'], 'Polygon')
        html = self.client.get(f'{url}?zona={zona.pk}').content.decode()
        self.assertIn('name="geometria"', html)
        self.assertIn('&quot;type&quot;:&quot;Polygon&quot;', html)
        # ids de la zona no chocan con los de la configuración
        self.assertEqual(html.count('id="id_ciudad"'), 1)


class CheckoutMapaTests(DomiciliosBase):
    def setUp(self):
        super().setUp()
        self.config = ConfiguracionDomicilios.objects.create(
            empresa=self.a, activo=True, ciudad='Bogotá', direccion='CL 10', latitud=Decimal('4.7'), longitud=Decimal('-74.1'))
        for barrio in ('Chapinero', 'Usaquén'):
            ZonaDomicilio.objects.create(configuracion=self.config, ciudad='Bogotá', barrio=barrio,
                                         clave_ciudad='bogota', clave_barrio=clave(barrio), tarifa=3000)

    def llenar_carrito(self):
        self.client.post(reverse('tienda_publica:carrito_agregar', args=[self.a.slug, self.pa_visible.producto_id]), {'cantidad': 1})

    def test_el_cliente_no_ve_campos_de_coordenadas_y_si_el_mapa(self):
        self.llenar_carrito()
        html = self.client.get(reverse('tienda_publica:checkout', args=[self.a.slug])).content.decode()
        self.assertIn('id="mapaEntregaLienzo"', html)
        self.assertIn('type="hidden" name="latitud_entrega"', html)
        self.assertIn('type="hidden" name="longitud_entrega"', html)
        self.assertNotIn('>Latitud<', html)
        self.assertIn('data-centro-lat="4.700000"', html)
        self.assertIn('vendor/leaflet/leaflet.js', html)
        self.assertNotIn('unpkg.com', html)
        self.assertIn('id="barriosDomicilio"', html)
        self.assertIn('list="barriosDomicilio"', html)

    def test_reglas_incluyen_barrios_por_ciudad(self):
        form = CheckoutForm(config=TiendaConfig.objects.get(empresa=self.a))
        self.assertEqual(form.reglas_domicilio['barrios'], {'Bogotá': ['Chapinero', 'Usaquén']})

    def test_error_de_ubicacion_se_muestra_sin_campos_visibles(self):
        self.llenar_carrito()
        datos = self.datos(tipo_entrega='envio', ciudad_entrega='Bogotá', barrio_entrega='Chapinero', direccion_entrega='CL 60 10 20',
                           notas_cliente='Portería', latitud_entrega='40.4168', longitud_entrega='-3.7038', clave='k-mapa')
        r = self.client.post(reverse('tienda_publica:checkout', args=[self.a.slug]), datos)
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'fuera de Colombia')

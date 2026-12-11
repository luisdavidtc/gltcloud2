"""Pruebas del borrador, publicación y alcance controlado del diseñador."""

import json
from unittest.mock import patch

from django.urls import reverse

from . import disenador
from inventory.models import ProductoEmpresa

from .models import DisenoTienda, SuscripcionNovedades, TiendaConfig
from .tests import TiendaBase


class DisenadorTests(TiendaBase):
    def setUp(self):
        super().setUp()
        self.entrar(self.admin_a, self.a)
        self.acciones = reverse('tienda:editor_acciones')
        self.publica = reverse('tienda_publica:catalogo', args=[self.a.slug])
        self.documento = disenador.plantilla('general')
        self.inicio = self.documento['paginas'][0]
        self.inicio['bloques'][1]['props']['titulo'] = 'Portada de prueba'

    def post(self, **datos):
        return self.client.post(self.acciones, json.dumps(datos), content_type='application/json')

    def test_publicacion_y_restauracion_independientes_del_borrador(self):
        self.assertContains(self.client.get(reverse('tienda:editor_visual')), 'Diseñar con IA')
        previa = self.post(accion='previa', documento=self.documento, pagina='inicio')
        self.assertContains(previa, 'Portada de prueba')
        self.assertContains(previa, self.pa_visible.producto.nombre)
        self.assertNotContains(previa, self.pb_visible.producto.nombre)
        self.assertNotContains(previa, self.pa_oculto.producto.nombre)
        self.assertEqual(self.post(accion='guardar', documento=self.documento, revision=0).status_code, 200)
        self.assertNotContains(self.client.get(self.publica), 'Portada de prueba')
        self.assertEqual(self.post(accion='publicar', documento=self.documento, revision=1).status_code, 400)
        self.assertEqual(self.post(accion='publicar', documento=self.documento, revision=1, confirmar=True).status_code, 200)
        self.assertContains(self.client.get(self.publica), 'Portada de prueba')
        ProductoEmpresa.objects.filter(pk=self.pa_visible.pk).update(precio_venta=42424)
        self.assertContains(self.client.get(self.publica), '42424')
        ProductoEmpresa.objects.filter(pk=self.pa_visible.pk).update(stock=0)
        self.assertNotContains(self.client.get(self.publica), self.pa_visible.producto.nombre)
        self.inicio['bloques'][1]['props']['titulo'] = 'Otro borrador'
        self.assertEqual(self.post(accion='guardar', documento=self.documento, revision=1).status_code, 409)
        self.assertEqual(self.post(accion='guardar', documento=self.documento, revision=2).status_code, 200)
        self.assertNotContains(self.client.get(self.publica), 'Otro borrador')
        self.assertEqual(self.post(accion='restaurar', version=1, revision=3).status_code, 200)
        self.assertEqual(DisenoTienda.objects.get(tienda__empresa=self.a).borrador['paginas'][0]['bloques'][1]['props']['titulo'],
                         'Portada de prueba')
        self.entrar(self.admin_b, self.b)
        self.assertEqual(self.post(accion='restaurar', version=1, revision=0).status_code, 400)

    def test_publicar_visual_activa_portada_haircare_y_conserva_codigo(self):
        config = TiendaConfig.objects.get(empresa=self.a)
        config.tema = 'haircare'
        config.save(update_fields=['tema'])
        codigo = reverse('tienda:editor_codigo')
        texto_codigo = '<h1>Portada de código</h1>'
        self.assertEqual(self.client.post(codigo, {
            'accion': 'publicar', 'revision': 0, 'html': texto_codigo, 'css': '',
        }).status_code, 302)
        self.assertContains(self.client.get(self.publica), 'Portada de código')
        self.inicio['bloques'].append({
            'id': 'video-tienda', 'tipo': 'video', 'responsive': {},
            'props': {'video': 'https://example.com/video.mp4'},
        })
        self.assertEqual(self.post(accion='publicar', documento=self.documento,
                                   revision=0, confirmar=True).status_code, 200)
        portada = self.client.get(self.publica)
        self.assertContains(portada, 'Portada de prueba')
        self.assertContains(portada, '<video controls playsinline')
        self.assertNotContains(portada, 'Portada de código')
        self.assertContains(self.client.get(self.publica, {'ver': 'catalogo'}), 'tema-haircare')
        estado = DisenoTienda.objects.get(tienda=config)
        self.assertEqual(estado.codigo_haircare['publicado']['html'], texto_codigo)
        self.assertEqual(self.client.post(codigo, {
            'accion': 'publicar', 'revision': 1, 'html': texto_codigo, 'css': '',
        }).status_code, 302)
        self.assertContains(self.client.get(self.publica), 'Portada de código')

    def test_plantilla_editorial_con_muestras_solo_en_previa_y_entrega_configurable(self):
        documento = disenador.plantilla('editorial_retail')
        ProductoEmpresa.objects.filter(empresa=self.a).update(visible_en_tienda=False)
        TiendaConfig.objects.filter(empresa=self.a).update(
            permite_recogida=False, permite_envio=True, instrucciones_entrega='Envíos de lunes a viernes.',
        )
        previa = self.post(accion='previa', documento=documento, pagina='inicio')
        self.assertContains(previa, 'Producto 1')
        self.assertContains(previa, 'Producto 4')
        self.assertContains(previa, '$0', count=4)
        self.assertContains(previa, 'ejemplo-1.webp')
        self.assertContains(previa, 'Envío a domicilio')
        self.assertNotContains(previa, 'Recogida en tienda')
        self.assertEqual(self.post(accion='publicar', documento=documento,
                                   revision=0, confirmar=True).status_code, 200)
        publicada = self.client.get(self.publica)
        self.assertContains(publicada, 'Envíos de lunes a viernes.')
        self.assertNotContains(publicada, 'Producto 1')
        self.assertNotContains(publicada, 'ejemplo-1.webp')
        TiendaConfig.objects.filter(empresa=self.a).update(permite_recogida=True, permite_envio=False)
        publicada = self.client.get(self.publica)
        self.assertContains(publicada, 'Recogida en tienda')
        self.assertNotContains(publicada, 'Envío a domicilio')

    def test_producto_nuevo_aparece_en_diseno_publicado_y_catalogo(self):
        for i in range(12):
            self._producto(self.a, f'Artículo {i:02d}', f'ART-{i}', 1, '1000', True)
        self.assertEqual(self.post(
            accion='publicar', documento=self.documento, revision=0, confirmar=True,
        ).status_code, 200)
        inicio = self.client.get(self.publica)
        self.assertNotContains(inicio, 'Zapato de prueba')
        self.assertIn('no-store', inicio['Cache-Control'])

        alta = reverse('tienda:catalogo_producto_nuevo')
        self.assertEqual(self.client.post(alta, {
            'nombre': 'Zapato de prueba', 'codigo': 'SKU-ZAPATO', 'unidad_medida': 'UND',
            'precio_venta': '11000', 'visible_en_tienda': 'on', 'bajo_pedido': 'on', 'dias_entrega': 5,
        }).status_code, 302)
        pe = ProductoEmpresa.objects.get(empresa=self.a, producto__codigo='SKU-ZAPATO')

        self.assertContains(self.client.get(self.publica), 'Zapato de prueba')
        ordenado = self.client.get(self.publica, {'orden': 'recientes'})
        self.assertEqual(ordenado.context['pagina'][0].pk, pe.pk)
        for filtros in ({'q': 'SKU-ZAPATO'}, {'categoria': pe.producto.categoria_id}):
            self.assertContains(self.client.get(self.publica, filtros), 'Zapato de prueba')
        ficha = reverse('tienda_publica:producto', args=[self.a.slug, pe.producto_id])
        self.assertContains(self.client.get(ficha), 'Entrega en 5 días')

    def test_bloques_nuevos_ocultar_y_renderizar_con_inventario_real(self):
        documento = disenador.plantilla('catalogo_tech')
        pagina = documento['paginas'][0]
        fila = next(b for b in pagina['bloques'] if b['tipo'] == 'productos')
        fila['props']['categoria'] = str(self.pa_visible.producto.categoria_id)
        fila['props']['titulo'] = 'Seleccionados por categoría'
        banner = next(b for b in pagina['bloques'] if b['tipo'] == 'banner_dividido')
        banner['oculto'] = True
        banner['props']['titulo'] = 'Una promoción oculta'
        documento['estilo'].update(aspecto='vertical', compra_rapida='ocultar', fuente_titulos='clasica')
        previa = self.post(accion='previa', documento=documento, pagina='inicio')
        self.assertContains(previa, 'Sección oculta en la tienda')
        self.assertContains(previa, 'Seleccionados por categoría')
        self.assertContains(previa, self.pa_visible.producto.nombre)
        self.assertNotContains(previa, self.pb_visible.producto.nombre)
        self.assertContains(previa, '--dv-aspecto:4/5')
        self.assertEqual(self.post(accion='publicar', documento=documento, revision=0, confirmar=True).status_code, 200)
        publica = self.client.get(self.publica)
        self.assertContains(publica, 'Seleccionados por categoría')
        self.assertNotContains(publica, 'Una promoción oculta')
        self.assertNotContains(publica, f'data-bloque="{banner["id"]}"')

    def test_ia_propone_estructura_sin_publicar_y_valida_las_referencias(self):
        datos = dict(accion='ia', documento=self.documento, pagina='inicio', alcance='pagina',
                     dispositivo='escritorio', instruccion='Agrega una pregunta frecuente')
        propuesto = {
            'mensaje': 'Agregué una pregunta', 'cambios': {},
            'agregar': [{'tipo': 'preguntas', 'props': {'titulo': '¿Cómo compro?', 'texto': 'Explora el catálogo.'}}],
        }
        with patch.dict('os.environ', {'OPENAI_API_KEY': 'prueba'}):
            with patch('tienda.views_editor.consultar_ia', return_value=propuesto):
                respuesta = self.post(**datos)
            with patch('tienda.views_editor.consultar_ia', return_value={
                'mensaje': 'Cambio inválido', 'cambios': {},
                'editar': [{'id': 'otro', 'props': {'titulo': 'Ajeno'}}],
            }):
                self.assertEqual(self.post(**datos).status_code, 400)
        self.assertEqual(respuesta.status_code, 200)
        pagina = respuesta.json()['documento']['paginas'][0]
        self.assertEqual(pagina['bloques'][-2]['tipo'], 'preguntas')
        self.assertFalse(DisenoTienda.objects.exists())

    def test_valida_enlaces_y_propiedades_de_apariencia(self):
        self.inicio['bloques'][1]['props'] = {'enlace': 'javascript:void(0)'}
        self.assertEqual(self.post(accion='guardar', documento=self.documento, revision=0).status_code, 400)
        self.inicio['bloques'][1]['props'] = {'color_texto': '#000000', 'texto': '<b>Ejemplo</b>', 'boton': 'Comprar'}
        previa = self.post(accion='previa', documento=self.documento, pagina='inicio')
        self.assertContains(previa, '&lt;b&gt;Ejemplo&lt;/b&gt;')
        self.assertNotContains(previa, '<b>Ejemplo</b>')

    def test_ia_devuelve_propuesta_en_el_alcance_sin_guardar(self):
        datos = dict(accion='ia', documento=self.documento, pagina='inicio', alcance='bloque',
                     dispositivo='movil', seleccion=self.inicio['bloques'][1]['id'], instruccion='Centra el banner')
        with patch.dict('os.environ', {'OPENAI_API_KEY': 'prueba'}):
            with patch('tienda.views_editor.consultar_ia', return_value={
                'mensaje': 'Centré el banner.', 'cambios': {'alineacion': 'centro'},
            }):
                respuesta = self.post(**datos)
            with patch('tienda.views_editor.consultar_ia', return_value={'mensaje': 'Inválido', 'cambios': {'precio': 0}}):
                self.assertEqual(self.post(**datos).status_code, 400)
        self.assertEqual(respuesta.status_code, 200)
        candidato = respuesta.json()['documento']
        self.assertEqual(candidato['paginas'][0]['bloques'][1]['responsive']['movil'], {'alineacion': 'centro'})
        self.assertEqual(candidato['estilo'], self.documento['estilo'])
        self.assertFalse(DisenoTienda.objects.exists())

    def test_pagina_y_suscripcion_publicadas(self):
        TiendaConfig.objects.filter(empresa=self.a).update(publicada=False)
        self.assertEqual(self.client.get(self.publica).status_code, 404)
        self.documento['paginas'].append({'slug': 'novedades', 'nombre': 'Novedades', 'bloques': [
            {'id': 'suscripcion', 'tipo': 'suscripcion', 'props': {}, 'responsive': {}},
        ]})
        self.assertEqual(self.post(accion='publicar', documento=self.documento, revision=0, confirmar=True).status_code, 200)
        pagina = reverse('tienda_publica:pagina_visual', args=[self.a.slug, 'novedades'])
        self.assertContains(self.client.get(pagina), 'Suscribirme')
        endpoint = reverse('tienda_publica:suscribir_novedades', args=[self.a.slug])
        datos = {'pagina': 'novedades', 'email': 'cliente@example.test', 'consentimiento': 'on'}
        self.client.post(endpoint, datos)
        self.client.post(endpoint, datos)
        self.assertEqual(SuscripcionNovedades.objects.filter(tienda__empresa=self.a).count(), 1)

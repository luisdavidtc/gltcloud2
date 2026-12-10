from django.test import Client
from django.urls import reverse

from . import codigo_tema, temas
from .models import DisenoTienda, TiendaConfig
from .tests_temas import TemasBase


class CodigoHaircareTests(TemasBase):
    def test_publicacion_por_empresa_con_previa_y_restauracion(self):
        self.entrar(self.admin_a, self.a)
        url = reverse('tienda:editor_codigo')
        self.assertContains(self.client.get(url), 'Guardar borrador')
        self.assertEqual([tema.codigo for tema in temas.lista_temas()], ['haircare'])
        datos = {
            'revision': 0, 'html': '<h1>Portada prueba</h1><hr data-bloque="productos">',
            'css': 'h1 { color: #301313; }',
        }
        previa = self.client.post(url, {**datos, 'accion': 'previa'})
        self.assertContains(previa, 'Portada prueba')
        self.assertContains(previa, 'Celular A')
        self.assertEqual(previa['X-Frame-Options'], 'SAMEORIGIN')
        self.assertFalse(DisenoTienda.objects.exists())
        self.assertEqual(self.client.post(url, {**datos, 'accion': 'guardar'}).status_code, 302)
        publico = Client()
        self.assertNotContains(publico.get(self.publica(self.a)), 'Portada prueba')
        self.assertContains(self.client.post(url, {**datos, 'accion': 'publicar'}), 'versión más reciente')
        self.assertEqual(self.client.post(url, {**datos, 'revision': 1, 'accion': 'publicar'}).status_code, 302)
        pagina = publico.get(self.publica(self.a))
        self.assertContains(pagina, 'Portada prueba')
        self.assertContains(pagina, '.hc-codigo h1')
        self.assertContains(pagina, 'Celular A')
        self.assertNotContains(publico.get(self.publica(self.b)), 'Portada prueba')
        self.assertEqual(self.client.post(url, {'revision': 2, 'accion': 'restaurar'}).status_code, 302)
        estado = DisenoTienda.objects.get(tienda__empresa=self.a).codigo_haircare
        self.assertEqual(estado['borrador']['html'], codigo_tema.validar(
            codigo_tema.HTML_BASE, codigo_tema.CSS_BASE)['html'])
        self.assertEqual(TiendaConfig.objects.get(empresa=self.a).tema, 'haircare')
        self.assertContains(publico.get(self.publica(self.a)), 'Portada prueba')

    def test_codigo_no_admite_scripts_ni_recursos_css_externos(self):
        documento = codigo_tema.validar(
            '<img src="https://example.com/photo.webp" onerror="alert(1)">'
            '<script>alert(2)</script><a href="javascript:alert(3)">Link</a>',
            '@media (max-width: 600px) { h1, p { font-size: 24px; } }',
        )
        self.assertNotIn('onerror', documento['html'])
        self.assertNotIn('<script', documento['html'])
        self.assertNotIn('javascript:', documento['html'])
        self.assertIn('.hc-codigo h1, .hc-codigo p', documento['css_publico'])
        with self.assertRaises(ValueError):
            codigo_tema.validar('<p>Hola</p>', 'p { background: url(https://example.com/a); }')

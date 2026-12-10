from io import BytesIO
from unittest.mock import Mock, patch

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client
from django.urls import reverse
from PIL import Image

from inventory.ia.almacenamiento import AlmacenamientoProductoIA, ErrorAlmacenamientoIA
from .tests import TiendaBase


class ImagenDisenoTests(TiendaBase):
    def subir(self):
        self.entrar(self.admin_a, self.a)
        salida = BytesIO()
        Image.new('RGB', (24, 24)).save(salida, 'PNG')
        imagen = SimpleUploadedFile('banner.png', salida.getvalue(), content_type='image/png')
        return self.client.post(reverse('tienda:editor_imagen'), {'imagen': imagen})

    @patch.dict('os.environ', {'VERCEL': '1'})
    def test_en_vercel_guarda_en_r2_y_renueva_el_enlace_temporal(self):
        r2 = Mock()
        r2.get_available_name.side_effect = lambda name, **kwargs: name
        r2._save.side_effect = lambda name, content: name
        r2.url.side_effect = [
            'https://bucket.example/imagen?firma=primera',
            'https://bucket.example/imagen?firma=segunda',
        ]
        with patch.object(AlmacenamientoProductoIA, 'r2', r2):
            respuesta = self.subir()
            self.assertEqual(respuesta.status_code, 200)
            url = respuesta.json()['url']
            self.assertTrue(url.startswith('/tienda/disenos/imagen/'))
            ruta = r2._save.call_args.args[0]
            self.assertTrue(ruta.startswith(f'tienda/disenos/{self.a.pk}/r2-'))
            self.assertEqual(Client().get(url)['Location'], 'https://bucket.example/imagen?firma=primera')
            self.assertEqual(Client().get(url)['Location'], 'https://bucket.example/imagen?firma=segunda')
            r2.url.assert_called_with(ruta)

    @patch.dict('os.environ', {'VERCEL': '1'})
    def test_error_de_almacenamiento_se_devuelve_como_json(self):
        with patch('tienda.views_editor.default_storage.save',
                   side_effect=ErrorAlmacenamientoIA('Falta configurar R2.')):
            respuesta = self.subir()
        self.assertEqual(respuesta.status_code, 503)
        self.assertEqual(respuesta.json()['error'], 'Falta configurar R2.')

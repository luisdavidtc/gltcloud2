from io import BytesIO
from unittest.mock import PropertyMock, patch

from django.core.files.storage import InMemoryStorage
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from PIL import Image

from inventory.ia.almacenamiento import AlmacenamientoProductoIA, ErrorAlmacenamientoIA
from inventory.models import Product

from .models import TiendaConfig
from .tests import TiendaBase


class ArchivosTiendaTests(TiendaBase):
    def png(self):
        archivo = BytesIO()
        Image.new('RGB', (8, 8), 'white').save(archivo, 'PNG')
        return SimpleUploadedFile('foto.png', archivo.getvalue(), content_type='image/png')

    def guardar_logo(self):
        return self.client.post(reverse('tienda:diseno'), {
            'seccion': 'identidad', 'logo': self.png(),
            'color_primario': '#0d6efd', 'color_secundario': '#212529', 'tipografia': 'moderna',
        })

    def guardar_producto(self, codigo):
        return self.client.post(reverse('tienda:catalogo_producto_nuevo'), {
            'nombre': 'Producto con foto', 'codigo': codigo, 'precio_venta': '20000',
            'unidad_medida': 'UND', 'imagen': self.png(),
        })

    @patch.dict('os.environ', {'VERCEL': '1'})
    def test_vercel_guarda_logo_e_imagen_en_r2(self):
        self.entrar(self.admin_a, self.a)
        bucket = InMemoryStorage()
        with patch.object(AlmacenamientoProductoIA, 'r2', new=bucket):
            self.assertEqual(self.guardar_logo().status_code, 302)
            self.assertEqual(self.guardar_producto('FOTO-1').status_code, 302)
        logo = TiendaConfig.objects.get(empresa=self.a).logo.name
        foto = Product.objects.get(empresa=self.a, codigo='FOTO-1').imagen.name
        self.assertRegex(logo, r'^tienda/logos/r2-[0-9a-f]{32}\.jpg$')
        self.assertRegex(foto, r'^productos/r2-[0-9a-f]{32}\.png$')
        self.assertTrue(bucket.exists(logo))
        self.assertTrue(bucket.exists(foto))

    @patch.dict('os.environ', {'VERCEL': '1'})
    def test_error_de_r2_muestra_mensaje_y_conserva_los_datos(self):
        self.entrar(self.admin_a, self.a)
        anterior = 'tienda/logos/logo-anterior.png'
        TiendaConfig.objects.filter(empresa=self.a).update(logo=anterior)
        error = ErrorAlmacenamientoIA('Falta configurar el bucket R2.')
        with patch.object(AlmacenamientoProductoIA, 'r2', new_callable=PropertyMock, side_effect=error):
            self.assertContains(self.guardar_logo(), str(error))
            self.assertContains(self.guardar_producto('FOTO-2'), str(error))
        self.assertEqual(TiendaConfig.objects.get(empresa=self.a).logo.name, anterior)
        self.assertFalse(Product.objects.filter(empresa=self.a, codigo='FOTO-2').exists())

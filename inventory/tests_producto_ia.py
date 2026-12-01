from io import BytesIO
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from PIL import Image

from accounts.models import CustomUser
from platform_admin.models import EmpresaModulo, Modulo
from tenants.models import Empresa

from .ia.fotos import MAX_BLOQUE, MAX_BYTES
from .ia.models import BorradorProductoIA, UsoProductoIA
from .ia.proveedor import ErrorIA
from .models import Category, Product


def imagen(formato='PNG'):
    salida = BytesIO()
    Image.new('RGB', (40, 55), '#2a54ad').save(salida, format=formato)
    return salida.getvalue()


class ProductoIATests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.empresa = Empresa.objects.create(nombre_comercial='Empresa A', nit='IA-100')
        cls.otra = Empresa.objects.create(nombre_comercial='Empresa B', nit='IA-200')
        modulo, _ = Modulo.objects.get_or_create(codigo='inventario', defaults={'nombre': 'Inventario'})
        for empresa in (cls.empresa, cls.otra):
            EmpresaModulo.objects.create(empresa=empresa, modulo=modulo)
        cls.dueno = CustomUser.objects.create_user(
            username='dueno-ia', role='admin', es_dueno=True, empresa=cls.empresa,
        )
        cls.otro = CustomUser.objects.create_user(
            username='dueno-b', role='admin', es_dueno=True, empresa=cls.otra,
        )
        cls.vendedor = CustomUser.objects.create_user(username='vendedor-ia', role='vendedor', empresa=cls.empresa)
        cls.categoria = Category.objects.create(empresa=cls.empresa, nombre='Accesorios')
        cls.categoria_otra = Category.objects.create(empresa=cls.otra, nombre='Privada')

    def setUp(self):
        self.client.force_login(self.dueno)
        self.inicio = reverse('inventory:ia_inicio')
        proveedor = patch('inventory.ia.views.proveedor_de')
        self.proveedor_de = proveedor.start()
        self.addCleanup(proveedor.stop)
        self.proveedor = self.proveedor_de.return_value
        self.proveedor.analizar_producto.return_value = {
            'titulo': 'Soporte azul', 'descripcion_corta': 'Soporte compacto.',
            'descripcion_larga': 'Soporte de escritorio para organizar el espacio.',
            'categoria_sugerida': 'Accesorio',
        }
        self.proveedor.generar_imagen.return_value = imagen()

    def iniciar(self):
        respuesta = self.client.post(self.inicio, {'contexto': 'Para escritorio'})
        self.assertEqual(respuesta.status_code, 201)
        return respuesta.json()

    def subir(self, rutas, datos, *, indice=0, offset=0, total=None):
        return self.client.post(rutas['subir'], {
            'indice': indice, 'offset': offset, 'total': total if total is not None else len(datos),
            'bloque': SimpleUploadedFile('foto.png', datos, content_type='image/png'),
        })

    def generar(self, rutas, formato='cuadrada'):
        return self.client.post(rutas['revision'], {
            'accion': 'generar', 'estilo': 'blanco', 'formato': formato, 'original': 'original-0',
        })

    def preparar(self):
        rutas = self.iniciar()
        self.assertTrue(self.subir(rutas, imagen()).json()['lista'])
        self.assertRedirects(self.client.post(rutas['revision'], {'accion': 'analizar'}), rutas['revision'])
        return rutas

    def test_flujo_normal_sin_guardado_hasta_post_final(self):
        self.assertContains(self.client.get(reverse('inventory:product_list')), 'Crear producto con IA')
        self.assertContains(self.client.get(reverse('inventory:product_create')), 'Crear producto con IA')
        rutas = self.preparar()
        self.assertEqual(self.proveedor.analizar_producto.call_args.args[1:], ('Para escritorio',))
        self.assertEqual(BorradorProductoIA.objects.get().categoria_id, self.categoria.pk)
        self.assertTrue(self.proveedor.analizar_producto.call_args.args[0][0].startswith(b'\xff\xd8'))
        self.assertRedirects(self.generar(rutas), rutas['revision'])
        self.assertRedirects(self.generar(rutas, 'vertical'), rutas['revision'])
        self.assertRedirects(self.generar(rutas, 'vertical'), rutas['revision'])
        borrador = BorradorProductoIA.objects.get()
        for formato, medidas in [('cuadrada', (1080, 1080)), ('vertical', (1080, 1350))]:
            url = reverse('inventory:ia_foto', args=[borrador.pk, formato])
            respuesta = self.client.get(url, {'descargar': '1'})
            self.assertEqual(respuesta.status_code, 200)
            self.assertIn('attachment', respuesta['Content-Disposition'])
            self.assertEqual(Image.open(BytesIO(b''.join(respuesta.streaming_content))).size, medidas)
        continuacion = {
            'accion': 'continuar', 'titulo': 'Nombre revisado', 'descripcion_corta': 'Texto corto',
            'descripcion_larga': 'Texto extenso', 'formato': 'vertical',
        }
        invalida = self.client.post(rutas['revision'], {**continuacion, 'categoria': self.categoria_otra.pk})
        self.assertFormError(invalida.context['form'], 'categoria', 'Escoja una opción válida. Esa opción no está entre las disponibles.')
        respuesta = self.client.post(rutas['revision'], {**continuacion, 'categoria': self.categoria.pk})
        formulario = respuesta.url
        form = self.client.get(formulario).context['form']
        self.assertEqual(form.initial['nombre'], 'Nombre revisado')
        self.assertEqual(form.initial['descripcion'], 'Texto corto\n\nTexto extenso')
        self.assertEqual(form.initial['categoria'], self.categoria)
        self.assertFalse(Product.objects.exists())
        with TemporaryDirectory() as raiz, self.settings(MEDIA_ROOT=raiz):
            campos = {'nombre': 'Nombre revisado', 'descripcion': form.initial['descripcion'],
                      'categoria': self.categoria.pk, 'precio_compra': '1000', 'precio_venta': '2000', 'stock': '2'}
            invalida = self.client.post(formulario, campos)
            self.assertContains(invalida, 'Foto principal sugerida')
            self.assertFalse(Product.objects.exists())
            guardada = self.client.post(formulario, {**campos, 'codigo': 'COD-IA-1'})
            self.assertRedirects(guardada, reverse('inventory:product_list'))
            producto = Product.objects.get(empresa=self.empresa)
            self.assertEqual(producto.codigo, 'COD-IA-1')
            self.assertTrue(producto.imagen.storage.exists(producto.imagen.name))
            self.assertEqual(producto.para_empresa(self.empresa).stock, 2)
            self.assertRedirects(self.client.post(formulario, {**campos, 'codigo': 'COD-IA-2'}), rutas['revision'])
            self.assertEqual(Product.objects.count(), 1)
        self.assertEqual(bytes(borrador.fotos.get(clave='original-0').datos), imagen())

    def test_guardado_envia_la_foto_del_asistente_a_r2(self):
        from unittest.mock import Mock

        rutas = self.preparar()
        self.assertRedirects(self.generar(rutas), rutas['revision'])
        borrador = BorradorProductoIA.objects.get()
        formulario = reverse('inventory:ia_producto', args=[borrador.pk, 'cuadrada'])
        backend = Mock()
        backend.get_available_name.side_effect = lambda name, **kwargs: name
        backend._save.side_effect = lambda name, contenido: name
        backend.url.return_value = 'https://r2.example.com/foto-firmada'
        with self.settings(PRODUCTO_IA_R2={'bucket_name': 'gltcloud-productos'}), patch(
            'inventory.ia.almacenamiento.AlmacenamientoProductoIA.r2', backend,
        ):
            respuesta = self.client.post(formulario, {'nombre': 'Producto R2', 'codigo': 'R2-1'})
            self.assertRedirects(respuesta, reverse('inventory:product_list'))
            foto = Product.objects.get(codigo='R2-1').imagen
            self.assertRegex(foto.name, r'^productos/ia-[0-9a-f]{32}[.]jpg$')
            self.assertEqual(backend._save.call_args.args[0], foto.name)
            self.assertEqual(foto.url, 'https://r2.example.com/foto-firmada')
            self.assertTrue(bytes(borrador.fotos.get(clave='original-0').datos))

    def test_validacion_tipos_tamano_cantidad_y_bloques(self):
        rutas = self.iniciar()
        self.assertEqual(self.subir(rutas, b'<script>falso</script>').status_code, 400)
        self.assertEqual(self.subir(rutas, b'a', total=MAX_BYTES + 1).status_code, 400)
        self.assertEqual(self.subir(rutas, b'a' * (MAX_BLOQUE + 1)).status_code, 400)
        self.assertEqual(self.subir(rutas, imagen(), indice=5).status_code, 400)
        for indice, formato in enumerate(('JPEG', 'PNG', 'WEBP', 'PNG', 'PNG')):
            datos = imagen(formato)
            mitad = len(datos) // 2
            self.assertFalse(self.subir(rutas, datos[:mitad], indice=indice, total=len(datos)).json()['lista'])
            self.assertEqual(self.subir(rutas, datos[mitad:], indice=indice, offset=mitad - 1, total=len(datos)).status_code, 409)
            self.assertTrue(self.subir(rutas, datos[mitad:], indice=indice, offset=mitad, total=len(datos)).json()['lista'])
        self.assertEqual(BorradorProductoIA.objects.get().fotos.filter(lista=True).count(), 5)

    def test_cuota_por_empresa_incluye_intentos_fallidos(self):
        with patch.dict('os.environ', {'PRODUCTO_IA_CUOTA_MENSUAL': '2'}):
            rutas = self.preparar()
            self.proveedor.generar_imagen.side_effect = ErrorIA('Error simulado')
            self.assertRedirects(self.generar(rutas), rutas['revision'])
            self.assertContains(self.client.post(rutas['revision'], {
                'accion': 'generar', 'estilo': 'blanco', 'formato': 'cuadrada', 'original': 'original-0',
            }, follow=True), 'cuota mensual')
            self.proveedor.generar_imagen.assert_called_once()
            self.assertEqual(set(UsoProductoIA.objects.filter(empresa=self.empresa).values_list('estado', flat=True)),
                             {'completa', 'fallida'})
            self.client.force_login(self.otro)
            self.preparar()
            self.assertEqual(UsoProductoIA.objects.filter(empresa=self.otra).count(), 1)

    def test_permisos_y_aislamiento_en_todas_las_rutas(self):
        rutas = self.preparar()
        borrador = BorradorProductoIA.objects.get()
        urls = [rutas['revision'], reverse('inventory:ia_foto', args=[borrador.pk, 'original-0']),
                reverse('inventory:ia_producto', args=[borrador.pk, 'cuadrada'])]
        self.client.force_login(self.otro)
        for url in urls:
            self.assertEqual(self.client.get(url).status_code, 404)
        self.assertEqual(self.subir(rutas, imagen()).status_code, 404)
        self.client.force_login(self.vendedor)
        self.assertEqual(self.client.get(self.inicio).status_code, 403)
        self.client.force_login(self.dueno)
        EmpresaModulo.objects.filter(empresa=self.empresa, modulo__codigo='inventario').update(activo=False)
        self.assertEqual(self.client.get(self.inicio).status_code, 403)

    def test_uso_mensual_muestra_la_cuota_de_la_empresa_activa(self):
        self.assertContains(self.client.get(reverse('inventory:product_list')), 'aria-label="Uso de IA"')
        UsoProductoIA.objects.create(empresa=self.otra, usuario=self.otro, tipo='imagen')
        rutas = self.preparar()
        self.generar(rutas)
        anterior = UsoProductoIA.objects.create(empresa=self.empresa, usuario=self.dueno, tipo='imagen')
        from datetime import timedelta
        from django.utils import timezone
        inicio_mes = timezone.localtime(timezone.now()).replace(day=1, hour=0, minute=0, second=0)
        UsoProductoIA.objects.filter(pk=anterior.pk).update(fecha=inicio_mes - timedelta(days=1))
        url = reverse('inventory:ia_uso')
        with patch.dict('os.environ', {'PRODUCTO_IA_CUOTAS_EMPRESA': '{"%s": 5}' % self.empresa.pk}):
            respuesta = self.client.get(url)
        for nombre, valor in {'consumidas': 2, 'limite': 5, 'disponibles': 3, 'analisis': 1, 'imagenes': 1}.items():
            self.assertEqual(respuesta.context[nombre], valor)
        self.client.force_login(self.vendedor)
        self.assertEqual(self.client.get(url).status_code, 403)

    def test_aviso_sin_credenciales(self):
        self.proveedor_de.side_effect = ErrorIA('Configura la clave de OpenAI.')
        self.assertContains(self.client.get(self.inicio), 'Configura la clave de OpenAI.')
        self.assertEqual(self.client.post(self.inicio).status_code, 400)
        self.assertFalse(BorradorProductoIA.objects.exists())


class ProveedorProductoIATests(TestCase):
    @patch('inventory.ia.proveedor.urlopen')
    def test_analisis_reintenta_error_transitorio(self, urlopen):
        import json
        from urllib.error import HTTPError

        from .ia.proveedor import OpenAIProducto

        respuesta = {'status': 'completed', 'output': [{'content': [{
            'type': 'output_text', 'text': '{"titulo":"Producto"}',
        }]}]}
        llamada = urlopen.return_value
        llamada.__enter__.return_value.read.return_value = json.dumps(respuesta).encode()
        urlopen.side_effect = [HTTPError('https://api.openai.com', 503, '', None, None), llamada]
        datos = OpenAIProducto('clave-simulada').analizar_producto([imagen('JPEG')], 'Marca')
        self.assertEqual(datos['titulo'], 'Producto')
        self.assertEqual(urlopen.call_count, 2)
        args, kwargs = urlopen.call_args
        self.assertEqual(args[0].full_url, 'https://api.openai.com/v1/responses')
        self.assertFalse(json.loads(args[0].data)['store'])
        self.assertEqual(kwargs['timeout'], 20)

    @patch('inventory.ia.proveedor.urlopen')
    def test_imagen_rechazo_de_credenciales_no_reintenta(self, urlopen):
        from urllib.error import HTTPError

        from .ia.proveedor import OpenAIProducto

        urlopen.side_effect = HTTPError('https://api.openai.com', 401, '', None, None)
        with self.assertRaisesMessage(ErrorIA, 'OpenAI rechazó la clave o el modelo'):
            OpenAIProducto('clave-simulada').generar_imagen(imagen('JPEG'), 'blanco', 'vertical')
        urlopen.assert_called_once()
        args, kwargs = urlopen.call_args
        self.assertEqual(args[0].full_url, 'https://api.openai.com/v1/images/edits')
        self.assertIn(b'1024x1536', args[0].data)
        self.assertEqual(kwargs['timeout'], 45)

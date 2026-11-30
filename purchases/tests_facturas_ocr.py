import json
import uuid
from datetime import date, timedelta
from io import BytesIO
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from inventory.models import Category, Product
from platform_admin.models import EmpresaModulo, Modulo
from providers.models import Proveedor
from tenants.models import Empresa

from .facturas_ocr import ILEGIBLE, extraer_factura
from .models import Compra, EscaneoFactura


class EscaneoFacturaTests(TestCase):
    def setUp(self):
        entorno = patch.dict('os.environ', {'OPENAI_API_KEY': 'prueba-ocr'})
        entorno.start()
        self.addCleanup(entorno.stop)
        self.empresa = Empresa.objects.create(nombre_comercial='Compras OCR', nit='991001', estado='activa')
        self.usuario = get_user_model().objects.create_user(username='compras-ocr', empresa=self.empresa,
                                                           role='admin', es_dueno=True)
        self.client.force_login(self.usuario)
        modulo, _ = Modulo.objects.get_or_create(codigo='compras', defaults={'nombre': 'Compras'})
        EmpresaModulo.objects.update_or_create(empresa=self.empresa, modulo=modulo, defaults={'activo': True})
        self.proveedor = Proveedor.objects.create(empresa=self.empresa, razon_social='Suministros', nit='900101-1')
        categoria = Category.objects.create(empresa=self.empresa, nombre='General')
        self.producto = Product.objects.create(empresa=self.empresa, categoria=categoria,
                                               nombre='Mouse', codigo='MOUSE')
        self.producto.para_empresa(self.empresa)
        self.referencia = str(uuid.uuid4())
        self.factura = {
            'legible': True, 'proveedor': 'Suministros', 'nit': '900.101-1', 'numero_factura': 'OCR-01',
            'fecha': '2025-01-12', 'descripcion': 'Útiles', 'subtotal': 100, 'total': 119, 'iva': 19, 'retencion': None,
            'productos': [{
                'nombre': 'Ratón de oficina', 'sku': 'MOUSE', 'codigo_barras': None, 'cantidad': 1,
                'costo_unitario': 119, 'costo_unitario_sin_iva': 100, 'descuento': 0,
                'subtotal': 119, 'iva_porcentaje': 19, 'confianza': 96,
            }],
        }
        self.archivo = b'%PDF-1.4 prueba escaneo'

    def escanear(self):
        with patch('purchases.views_facturas.extraer_factura', return_value=self.factura):
            return self.client.post(reverse('scan_factura'), {
                'referencia_compra': self.referencia,
                'archivo': SimpleUploadedFile('factura.pdf', self.archivo, content_type='application/pdf'),
            })

    def compra_post(self, **cambios):
        return {
            'proveedor': self.proveedor.pk, 'forma_pago': 'credito', 'accion': 'confirmar',
            'fecha_documento': date(2025, 1, 12), 'numero_factura_proveedor': 'OCR-01',
            'referencia_compra': self.referencia, 'descuento_porcentaje': '0', 'iva_porcentaje': '19',
            'costos_incluyen_iva': '0', 'producto_id': [self.producto.pk], 'cantidad': ['1'],
            'costo_unitario': ['100'], 'descuento_item': ['0'], 'iva_item': ['19'],
            'ocr_indice': ['0'], **cambios,
        }

    def test_escaneo_revision_borrador_y_confirmacion(self):
        with TemporaryDirectory() as carpeta, self.settings(MEDIA_ROOT=carpeta):
            respuesta = self.escanear()
            self.assertEqual(respuesta.status_code, 200)
            datos = respuesta.json()
            self.assertEqual(datos['productos'][0]['producto']['id'], self.producto.pk)
            self.assertEqual(datos['proveedor_existente']['id'], self.proveedor.pk)
            self.assertEqual(datos['subtotal'], 100)

            url = reverse('purchases:purchase_create')
            sin_verificar = self.client.post(url, self.compra_post())
            self.assertContains(sin_verificar, 'Verifica todas las filas')
            eliminar_linea = self.client.post(url, self.compra_post(ocr_indice=['']))
            self.assertContains(eliminar_linea, 'Conserva todas las líneas detectadas')
            self.assertFalse(Compra.objects.exists())

            borrador = self.client.post(url, self.compra_post(
                accion='borrador', escaneo_factura=datos['escaneo_id'], producto_id=[''],
            ))
            self.assertEqual(borrador.status_code, 302)
            compra = Compra.objects.get()
            self.assertEqual(compra.estado, Compra.Estado.BORRADOR)
            self.assertEqual(compra.items.count(), 0)
            self.assertEqual(compra.adjuntos.count(), 1)

            editar = reverse('purchases:purchase_edit', args=[compra.pk])
            inicial = self.client.get(editar).context['compra_inicial']
            self.assertEqual(inicial['items'][0]['ocr_indice'], 0)
            self.assertFalse(inicial['items'][0]['ocr_verificado'])
            self.assertEqual(inicial['escaneo']['archivo'], 'factura.pdf')
            nuevo_pendiente = self.client.post(editar, self.compra_post(producto_id=[''], ocr_verificado=['0']))
            self.assertContains(nuevo_pendiente, 'Verifica todas las filas')

            confirmada = self.client.post(editar, self.compra_post(costo_unitario=['101'], ocr_verificado=['0']))
            self.assertEqual(confirmada.status_code, 302)
            compra.refresh_from_db()
            self.assertEqual(compra.estado, Compra.Estado.CONFIRMADA)
            self.assertEqual(compra.items.get().confianza_ocr, 96)
            self.assertEqual(str(compra.total), '120.19')
            escaneo = EscaneoFactura.objects.get()
            self.assertEqual(escaneo.usuario, self.usuario)
            self.assertEqual(escaneo.extraccion['productos'][0]['costo_unitario_sin_iva'], 100)
            self.assertEqual(escaneo.revisiones[-1]['productos'][0]['costo_unitario'], '101')
            adjunto = self.client.get(reverse('purchases:adjunto', args=[compra.adjuntos.get().pk]))
            self.assertIn('factura.pdf', adjunto['Content-Disposition'])
            self.assertEqual(b''.join(adjunto.streaming_content), self.archivo)
            adjunto.close()

    def test_archivo_no_valido_y_auditoria_de_documento_ilegible(self):
        url = reverse('scan_factura')
        invalido = self.client.post(url, {'archivo': SimpleUploadedFile('factura.pdf', b'no es PDF')})
        self.assertEqual(invalido.status_code, 400)
        with patch('purchases.views_facturas.extraer_factura', side_effect=ValidationError(ILEGIBLE)):
            respuesta = self.client.post(url, {'archivo': SimpleUploadedFile('factura.pdf', self.archivo)})
        self.assertEqual(respuesta.status_code, 422)
        self.assertEqual(respuesta.json()['error'], ILEGIBLE)
        self.assertEqual(EscaneoFactura.objects.get(estado='ilegible').nombre_archivo, 'factura.pdf')


    def test_servicio_envia_pdf_o_imagen_y_lee_json_estructurado(self):
        salida = {'status': 'completed', 'output': [{'content': [
            {'type': 'output_text', 'text': json.dumps(self.factura)},
        ]}]}
        for mime, tipo, campo in (
            ('application/pdf', 'input_file', 'file_data'),
            ('image/webp', 'input_image', 'image_url'),
        ):
            with self.subTest(mime=mime), patch(
                'purchases.facturas_ocr.urlopen', return_value=BytesIO(json.dumps(salida).encode()),
            ) as llamada, patch('purchases.facturas_ocr._texto_de_apoyo', return_value='Factura de ejemplo'):
                archivo = BytesIO(b'documento')
                datos = extraer_factura(archivo, mime, token='prueba-ocr')
                cuerpo = json.loads(llamada.call_args.args[0].data)
                contenido = cuerpo['input'][0]['content'][0]
                self.assertEqual(contenido['type'], tipo)
                self.assertTrue(contenido[campo].startswith(f'data:{mime};base64,'))
                self.assertIn('Factura de ejemplo', cuerpo['input'][0]['content'][1]['text'])
                self.assertFalse(cuerpo['store'])
                self.assertEqual(cuerpo['text']['format']['type'], 'json_schema')
                self.assertEqual(datos['productos'][0]['confianza'], 96)
                self.assertEqual(archivo.tell(), 0)


    def test_scan_requiere_llave_y_rechaza_otro_escaneo_activo(self):
        with patch.dict('os.environ', {'OPENAI_API_KEY': ''}):
            respuesta = self.escanear()
        self.assertEqual(respuesta.status_code, 400)
        self.assertEqual(respuesta.json()['error'], 'Configura OPENAI_API_KEY para escanear facturas')
        activo = EscaneoFactura.objects.create(empresa=self.empresa, usuario=self.usuario, estado='procesando')
        self.assertEqual(self.escanear().status_code, 429)
        EscaneoFactura.objects.filter(pk=activo.pk).update(creado=timezone.now() - timedelta(minutes=11))
        self.assertEqual(self.escanear().status_code, 200)
        activo.refresh_from_db()
        self.assertEqual(activo.estado, 'error_servicio')


    def test_archivo_grande_se_reune_y_escanea_una_sola_vez(self):
        url = reverse('scan_factura')
        carga_id = str(uuid.uuid4())
        max_parte = 4 * 1024 * 1024
        pdf = self.archivo.ljust(max_parte * 2 + 30, b' ')
        base = {'carga_id': carga_id, 'referencia_compra': self.referencia}

        def parte(offset, ultimo=False):
            return self.client.post(url, {
                **base, 'offset': str(offset), 'ultima': '1' if ultimo else '0',
                'archivo': SimpleUploadedFile('factura-grande.pdf', pdf[offset:offset + max_parte]),
            })

        with patch('purchases.views_facturas.extraer_factura', return_value=self.factura) as extraer:
            self.assertEqual(parte(0).status_code, 202)
            self.assertEqual(self.escanear().status_code, 429)
            self.assertEqual(parte(max_parte * 2, ultimo=True).status_code, 409)
            self.assertEqual(parte(max_parte).status_code, 202)
            self.assertEqual(parte(max_parte * 2, ultimo=True).status_code, 200)
            extraer.assert_called_once()
        self.assertEqual(bytes(EscaneoFactura.objects.get(pk=carga_id).contenido_archivo), pdf)

"""Acciones de factura: PDF, correo, WhatsApp, reintentos y permisos.

Ejecutar con: python manage.py test sales.tests_acciones
"""

from unittest import mock
from urllib.parse import parse_qs, urlparse

from django.core import mail
from django.test import override_settings
from django.urls import reverse

from inventory.tests_kardex import BaseKardex
from sales import documentos
from sales.models import EnvioVenta, Sale


@override_settings(EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend')
class AccionesFacturaTests(BaseKardex):

    def setUp(self):
        super().setUp()
        self.venta = self.vender(2)
        self.cliente.email = 'ana@correo.com'
        self.cliente.celular = '300 123 4567'
        self.cliente.save()

    def test_pdf_se_descarga_y_no_modifica_la_venta(self):
        antes = Sale.objects.filter(pk=self.venta.pk).values().first()
        r = self.client.get(reverse('sales:sale_pdf', args=[self.venta.pk]))
        self.assertEqual((r.status_code, r['Content-Type'], r.content[:4]), (200, 'application/pdf', b'%PDF'))
        self.assertIn(b'/MediaBox [ 0 0 595.2756 841.8898 ]', r.content)
        self.assertTrue(r['Content-Disposition'].startswith('attachment'))
        vista = self.client.get(reverse('sales:sale_pdf', args=[self.venta.pk]), {'vista': '1'})
        self.assertTrue(vista['Content-Disposition'].startswith('inline'))
        self.assertIn('attachment', r['Content-Disposition'])
        self.assertEqual(Sale.objects.filter(pk=self.venta.pk).values().first(), antes)

    def test_pdf_de_venta_anulada_y_a_credito(self):
        self.client.post(reverse('sales:sale_void', args=[self.venta.pk]), {'motivo': 'Anulación de prueba', 'confirmar': 'on'})
        self.assertEqual(self.client.get(reverse('sales:sale_pdf', args=[self.venta.pk])).status_code, 200)

    def test_correo_con_pdf_adjunto_y_registro(self):
        r = self.client.post(reverse('sales:sale_email', args=[self.venta.pk]), {'correo': 'ana@correo.com'})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(len(mail.outbox), 1)
        m = mail.outbox[0]
        self.assertEqual(m.to, ['ana@correo.com'])
        self.assertEqual(m.attachments[0][0].endswith('.pdf'), True)
        self.assertEqual(m.attachments[0][2], 'application/pdf')
        self.assertTrue(m.attachments[0][1][:4] == b'%PDF')
        e = EnvioVenta.objects.get()
        self.assertEqual((e.canal, e.estado, e.intentos, e.usuario), ('correo', 'enviado', 1, self.dueno))

    def test_correo_invalido_no_envia(self):
        self.client.post(reverse('sales:sale_email', args=[self.venta.pk]), {'correo': 'no-es-correo'})
        self.assertEqual((len(mail.outbox), EnvioVenta.objects.count()), (0, 0))

    def test_correo_fallido_queda_registrado_y_se_reintenta_sin_tocar_la_venta(self):
        url = reverse('sales:sale_email', args=[self.venta.pk])
        total = Sale.objects.get(pk=self.venta.pk).total
        with mock.patch('sales.views_acciones.EmailMessage.send', side_effect=OSError('SMTP caído')):
            self.client.post(url, {'correo': 'ana@correo.com'})
        e = EnvioVenta.objects.get()
        self.assertEqual((e.estado, e.intentos), ('fallido', 1))
        self.assertIn('SMTP caído', e.error)
        self.assertEqual(Sale.objects.get(pk=self.venta.pk).total, total)       # la venta no se afecta
        self.client.post(reverse('sales:envio_reintentar', args=[self.venta.pk, e.pk]))
        e.refresh_from_db()
        self.assertEqual((e.estado, e.intentos, EnvioVenta.objects.count(), len(mail.outbox)), ('enviado', 2, 1, 1))
        # un envío ya exitoso no se reintenta
        self.client.post(reverse('sales:envio_reintentar', args=[self.venta.pk, e.pk]))
        self.assertEqual(len(mail.outbox), 1)

    def test_whatsapp_genera_enlace_con_mensaje_y_registra(self):
        r = self.client.post(reverse('sales:sale_whatsapp', args=[self.venta.pk]), {'telefono': '300 123 4567'})
        self.assertEqual(r.status_code, 302)
        u = urlparse(r['Location'])
        self.assertEqual((u.netloc, u.path), ('wa.me', '/573001234567'))
        texto = parse_qs(u.query)['text'][0]
        self.assertIn('Ana', texto)
        self.assertIn(self.venta.numero, texto) if not self.venta.numero_factura else self.assertIn(str(self.venta.numero_factura), texto)
        e = EnvioVenta.objects.get()
        self.assertEqual((e.canal, e.estado, e.destinatario), ('whatsapp', 'compartido', '573001234567'))

    def test_whatsapp_sin_telefono_valido_no_bloquea(self):
        self.cliente.celular = self.cliente.telefono = ''
        self.cliente.save()
        r = self.client.post(reverse('sales:sale_whatsapp', args=[self.venta.pk]), {'telefono': '123'})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(r['Location'], reverse('sales:sale_detail', args=[self.venta.pk]))
        self.assertEqual(EnvioVenta.objects.count(), 0)

    def test_normalizar_telefono(self):
        n = documentos.normalizar_telefono
        self.assertEqual((n('3001234567'), n('+57 300-123-4567'), n('0057 3001234567'), n('12345'), n('')),
                         ('573001234567', '573001234567', '573001234567', '', ''))

    def test_plantilla_con_llaves_desconocidas_no_rompe(self):
        from company.utils import obtener_configuracion_empresa
        wa = obtener_configuracion_empresa(self.matriz)['whatsapp_cfg']
        wa.mensaje_venta = 'Hola {nombre_inexistente}'
        wa.save()
        self.assertIn('gracias por tu compra', documentos.mensaje_whatsapp(self.venta))

    def test_detalle_muestra_menu_y_envios(self):
        self.client.post(reverse('sales:sale_whatsapp', args=[self.venta.pk]), {'telefono': '3001234567'})
        html = self.client.get(reverse('sales:sale_detail', args=[self.venta.pk])).content.decode()
        for txt in ('Acciones', 'Correo PDF', 'Compartir por WhatsApp', 'Compartido', reverse('sales:sale_pdf', args=[self.venta.pk])):
            self.assertIn(txt, html)

    def test_permisos_y_aislamiento(self):
        self.entrar(self.gerente)
        for nombre in ('sale_pdf',):
            self.assertEqual(self.client.get(reverse('sales:' + nombre, args=[self.venta.pk])).status_code, 403)
        self.entrar(self.admin_ajena)
        self.assertEqual(self.client.get(reverse('sales:sale_pdf', args=[self.venta.pk])).status_code, 404)
        self.assertEqual(self.client.post(reverse('sales:sale_email', args=[self.venta.pk]), {'correo': 'a@b.co'}).status_code, 404)
        self.assertEqual(self.client.get(reverse('sales:sale_email', args=[self.venta.pk])).status_code, 405)

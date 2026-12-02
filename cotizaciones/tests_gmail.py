import base64
import json
from email import policy
from io import BytesIO
from email.parser import BytesParser
from unittest.mock import patch
from urllib.error import HTTPError

from django.core.mail import EmailMultiAlternatives
from django.test import SimpleTestCase

from .gmail import ErrorGmail, enviar_gmail, gmail_seleccionado


@patch.dict('os.environ', {
    'COTIZACIONES_GMAIL_CLIENT_ID': 'id-ficticio',
    'COTIZACIONES_GMAIL_CLIENT_SECRET': 'secreto-ficticio',
    'COTIZACIONES_GMAIL_REFRESH_TOKEN': 'refresh-ficticio',
})
class GmailCotizacionTests(SimpleTestCase):
    @patch('cotizaciones.gmail._json_post', side_effect=[{'access_token': 'token'}, {'id': 'mensaje'}])
    def test_envia_con_pdf_al_destinatario_registrado(self, enviar):
        correo = EmailMultiAlternatives(
            'Cotización', 'Adjuntamos el documento', 'info@example.com', ['cliente@example.com'],
        )
        correo.attach('Cotizacion.pdf', b'%PDF-1.4', 'application/pdf')
        self.assertTrue(enviar_gmail(correo))
        url, datos, _ = enviar.call_args.args
        self.assertEqual(url, 'https://gmail.googleapis.com/gmail/v1/users/me/messages/send')
        mensaje = BytesParser(policy=policy.default).parsebytes(base64.urlsafe_b64decode(json.loads(datos)['raw']))
        self.assertEqual(mensaje['To'], 'cliente@example.com')
        self.assertEqual(mensaje['From'], 'info@example.com')
        self.assertEqual(next(mensaje.iter_attachments()).get_filename(), 'Cotizacion.pdf')

    @patch('cotizaciones.gmail._json_post')
    def test_no_reenvia_si_gmail_rechaza(self, enviar):
        enviar.side_effect = [{'access_token': 'token'}, HTTPError('', 403, 'detalle privado', None, None)]
        with self.assertRaisesMessage(ErrorGmail, 'HTTP 403'):
            enviar_gmail(EmailMultiAlternatives('Cotización', 'PDF', 'info@example.com', ['cliente@example.com']))
        self.assertEqual(enviar.call_count, 2)

    @patch.dict('os.environ', {'COTIZACIONES_CORREO_TRANSPORTE': ''})
    def test_credenciales_activan_gmail_sin_selector(self):
        self.assertTrue(gmail_seleccionado())

    @patch.dict('os.environ', {'COTIZACIONES_GMAIL_REFRESH_TOKEN': ''})
    def test_indica_la_variable_faltante(self):
        self.assertTrue(gmail_seleccionado())
        with self.assertRaisesMessage(ErrorGmail, 'COTIZACIONES_GMAIL_REFRESH_TOKEN'):
            enviar_gmail(None)

    @patch('cotizaciones.gmail._json_post')
    def test_muestra_codigo_oauth_sin_exponer_respuesta(self, enviar):
        for codigo, esperado in [
            ('invalid_grant', 'invalid_grant'),
            ('invalid_client', 'invalid_client'),
            ('contenido privado', 'HTTP 400'),
            (['invalid_grant'], 'HTTP 400'),
        ]:
            with self.subTest(codigo=codigo):
                cuerpo = json.dumps({'error': codigo, 'error_description': 'detalle privado'})
                enviar.side_effect = HTTPError('', 400, '', None, BytesIO(cuerpo.encode()))
                with self.assertRaisesMessage(ErrorGmail, esperado) as error:
                    enviar_gmail(None)
                self.assertNotIn('privado', str(error.exception))

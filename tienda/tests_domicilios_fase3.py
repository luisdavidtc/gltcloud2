"""Pruebas del portal del domiciliario de la Fase 3."""
from io import BytesIO
from urllib.parse import urlencode
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core import mail
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import Client
from django.urls import reverse
from PIL import Image

from tienda.domicilios_models import Domiciliario, OperacionDomicilio
from tienda.domicilios_services import PIN_MAX_INTENTOS, disponibles
from tienda.tests_domicilios_fase2 import Fase2Base


class PortalFase3Tests(Fase2Base):
    def setUp(self):
        super().setUp()
        self.portal = reverse('tienda:domiciliario_panel')
        self.disponibilidad = reverse('tienda:domiciliario_disponibilidad')

    def servicio(self, *, pin=False, **datos):
        if pin:
            self.config.exigir_pin_entrega = True
            self.config.save(update_fields=['exigir_pin_entrega'])
        pedido = self.listo('fase3', **datos)
        servicio = self.asignar(pedido)
        self.entrar(self.u, self.a)
        return pedido, servicio, reverse('tienda:domiciliario_servicio', args=[servicio.token])

    def hacia_cliente(self, servicio):
        self.hasta_recogido(servicio)
        self.avanzar(servicio, 'hacia_cliente')

    @staticmethod
    def foto():
        archivo = BytesIO()
        Image.new('RGB', (12, 12), 'red').save(archivo, 'PNG')
        return SimpleUploadedFile('entrega.png', archivo.getvalue(), content_type='image/png')

    def entregar(self, url, **extra):
        datos = {'estado': 'entregado', 'foto': self.foto(), 'latitud': '4.7', 'longitud': '-74.1'}
        return self.client.post(url, {**datos, **extra})

    def test_acciones_segun_transiciones_y_envio_post_basico(self):
        _, servicio, url = self.servicio()
        for estado, texto, alternativo in (
            ('aceptado', 'Acepto', 'Rechazar'),
            ('hacia_tienda', 'Voy a la tienda', 'Reportar incidencia'),
            ('recogido', 'Recogí el pedido', 'Reportar incidencia'),
            ('hacia_cliente', 'Voy donde el cliente', 'Reportar incidencia'),
        ):
            with self.subTest(estado=estado):
                pagina = self.client.get(url)
                self.assertContains(pagina, texto)
                self.assertContains(pagina, alternativo)
                self.assertNotContains(pagina, f'id_{estado}_foto')
                self.assertContains(pagina, 'Foto opcional', count=1)
                self.assertNotContains(pagina, '<select')
                self.assertContains(pagina, 'type="hidden" name="latitud"')
                invalido = self.client.post(url, {'estado': 'entregado', 'nota': 'Conservar esta nota'})
                self.assertContains(invalido, 'Ese cambio de estado no está disponible.', status_code=400)
                self.assertContains(invalido, 'Conservar esta nota', status_code=400)
                self.assertRedirects(self.client.post(url, {'estado': estado}), url)
                servicio.refresh_from_db()
                self.assertEqual(servicio.estado, estado)
        self.assertContains(self.client.get(url), 'name="foto"')

    def test_entrega_foto_y_ubicacion_pin_apagado_por_defecto(self):
        pedido, servicio, url = self.servicio()
        self.assertFalse(self.config.exigir_pin_entrega)
        self.assertEqual(servicio.pin_cifrado, '')
        self.hacia_cliente(servicio)
        self.assertNotContains(self.client.get(url), 'name="pin"')
        self.assertNotContains(Client().get(reverse('tienda_publica:pedido_reparto',
                                                      args=[self.a.slug, pedido.token])), 'Tu código')
        sin_foto = self.client.post(url, {'estado': 'entregado', 'latitud': '4.7', 'longitud': '-74.1'})
        self.assertContains(sin_foto, 'Adjunta una foto', status_code=400)
        sin_ubicacion = self.client.post(url, {'estado': 'entregado', 'foto': self.foto(), 'nota': 'Dejé una nota'})
        self.assertContains(sin_ubicacion, 'Activa el permiso de ubicación', status_code=400)
        self.assertContains(sin_ubicacion, 'Dejé una nota', status_code=400)
        self.assertContains(self.entregar(url, latitud='91'), 'value="91"', status_code=400)
        servicio.refresh_from_db()
        self.assertTrue(servicio.abierto)
        self.assertRedirects(self.entregar(url), url)
        evento = servicio.eventos.get(estado='entregado')
        self.assertEqual(bytes(evento.foto)[:2], bytes.fromhex('ffd8'))
        self.assertEqual(str(evento.latitud), '4.700000')

    def test_incidencia_con_nota_obligatoria_y_foto_opcional(self):
        _, servicio, url = self.servicio()
        self.avanzar(servicio, 'aceptado')
        invalido = self.client.post(url, {'estado': 'incidencia', 'nota': '  '})
        self.assertContains(invalido, 'Describe la incidencia.', status_code=400)
        valido = self.client.post(url, {'estado': 'incidencia', 'nota': 'Moto averiada', 'foto': self.foto()})
        self.assertRedirects(valido, url)
        evento = servicio.eventos.get(estado='incidencia')
        self.assertEqual(evento.nota, 'Moto averiada')
        self.assertIsNotNone(evento.foto)
        self.assertIsNone(evento.latitud)

    def test_contacto_navegacion_y_direccion_sin_coordenadas(self):
        self.config.latitud, self.config.longitud = '4.61', '-74.08'
        self.config.save(update_fields=['latitud', 'longitud'])
        pedido, servicio, url = self.servicio(cliente_telefono='+57 310-123 4567')
        local = self.client.get(url)
        for enlace in ('tel:+573101234567', 'https://wa.me/573101234567',
                       'https://www.google.com/maps/dir/?api=1&amp;destination=4.610000,-74.080000',
                       'https://waze.com/ul?ll=4.610000,-74.080000&amp;navigate=yes'):
            self.assertContains(local, enlace)
        self.assertContains(local, 'rel="noopener noreferrer"', count=4)
        self.assertNotContains(local, pedido.cliente_email)
        self.assertNotContains(local, '<iframe')
        self.assertNotContains(local, 'cdn.jsdelivr')
        self.hacia_cliente(servicio)
        self.assertContains(self.client.get(url), 'destination=4.700000,-74.100000')
        pedido.latitud_entrega = pedido.longitud_entrega = None
        pedido.cliente_telefono = '310 123-4567'
        pedido.save(update_fields=['latitud_entrega', 'longitud_entrega', 'cliente_telefono'])
        texto = urlencode({'destination': servicio.destino})
        destino = self.client.get(url)
        self.assertContains(destino, texto)
        self.assertContains(destino, 'https://wa.me/573101234567')
        self.assertNotContains(destino, 'waze.com')

    def test_disponibilidad_auditoria_y_servicio_abierto(self):
        self.entrar(self.u, self.a)
        self.assertEqual(self.client.get(self.disponibilidad).status_code, 405)
        protegido = Client(enforce_csrf_checks=True)
        protegido.force_login(self.u)
        sesion = protegido.session
        sesion['empresa_activa_id'] = self.a.pk
        sesion.save()
        self.assertEqual(protegido.post(self.disponibilidad, {'disponible': '0'}).status_code, 403)
        self.assertRedirects(self.client.post(self.disponibilidad, {
            'disponible': '0', 'domiciliario': self.d2.pk, 'empresa': self.b.pk,
        }), self.portal)
        self.d.refresh_from_db()
        self.d2.refresh_from_db()
        self.assertFalse(self.d.disponible)
        self.assertTrue(self.d2.disponible)
        self.assertNotIn(self.d, disponibles(self.a))
        auditoria = OperacionDomicilio.objects.get(usuario=self.u)
        self.assertEqual((auditoria.empresa_id, auditoria.objeto_id, auditoria.accion),
                         (self.a.pk, self.d.pk, 'No disponible en portal'))
        pedido = self.listo('no-disponible')
        with self.assertRaisesMessage(ValueError, 'no está disponible'):
            self.asignar(pedido)
        self.client.post(self.disponibilidad, {'disponible': '1'})
        self.assertIn(self.d, disponibles(self.a))
        servicio = self.asignar(pedido)
        pagina = self.client.post(self.disponibilidad, {'disponible': '0'}, follow=True)
        self.assertContains(pagina, 'Termina tu servicio actual')
        self.assertContains(pagina, 'Abrir servicio actual')
        self.assertContains(pagina, 'Historial reciente')
        self.assertContains(pagina, 'data-total="1"')
        self.assertContains(pagina, 'data-sonido')
        self.assertContains(pagina, str(servicio.token))
        self.d.refresh_from_db()
        self.assertTrue(self.d.disponible)
        self.assertEqual(OperacionDomicilio.objects.filter(usuario=self.u).count(), 2)

    def test_pin_publico_aislado_limitado_y_recuperable(self):
        with patch('tienda.domicilios_services.secrets.randbelow', return_value=81):
            pedido, servicio, url = self.servicio(pin=True)
        codigo = '0081'
        self.assertTrue(servicio.pin_cifrado)
        self.assertNotEqual(codigo, servicio.pin_cifrado)
        publico = reverse('tienda_publica:pedido', args=[self.a.slug, pedido.token])
        fragmento = reverse('tienda_publica:pedido_reparto', args=[self.a.slug, pedido.token])
        anonimo = Client()
        self.assertContains(anonimo.get(publico), f'<strong>{codigo}</strong>')
        antes = anonimo.get(fragmento)
        self.assertContains(antes, f'<strong>{codigo}</strong>')
        self.assertIn('no-store', antes['Cache-Control'])
        self.assertEqual(anonimo.get(reverse('tienda_publica:pedido_reparto',
                                            args=[self.b.slug, pedido.token])).status_code, 404)
        self.assertNotContains(self.client.get(self.portal), f'<strong>{codigo}</strong>')
        self.hacia_cliente(servicio)
        self.assertContains(self.client.get(url), 'name="pin"')
        self.assertNotContains(self.client.get(url), f'value="{codigo}"')
        self.assertContains(self.entregar(url), 'Digita el código', status_code=400)
        for intento in range(1, PIN_MAX_INTENTOS + 1):
            error = self.entregar(url, pin='9876', nota='Nota que se conserva')
            mensaje = f'Intentos restantes: {PIN_MAX_INTENTOS - intento}.' if intento < PIN_MAX_INTENTOS else 'Código bloqueado'
            self.assertContains(error, mensaje, status_code=400)
            self.assertContains(error, 'Nota que se conserva', status_code=400)
            self.assertNotContains(error, 'value="9876"', status_code=400)
            servicio.refresh_from_db()
            self.assertEqual(servicio.pin_intentos, intento)
        self.assertContains(self.entregar(url, pin=codigo), 'Código bloqueado', status_code=400)
        despacho = reverse('tienda:domicilio_asignacion', args=[pedido.pk])
        self.entrar(self.admin_b, self.b)
        self.assertEqual(self.client.post(despacho, {'accion': 'renovar_pin', 'nota': 'Confirmado'}).status_code, 404)
        self.entrar(self.admin_a, self.a)
        self.assertContains(self.client.get(despacho), 'Emitir un código nuevo')
        self.assertNotContains(self.client.get(despacho), f'<strong>{codigo}</strong>')
        self.client.post(despacho, {'accion': 'renovar_pin', 'nota': ' '})
        servicio.refresh_from_db()
        self.assertEqual(servicio.pin_intentos, PIN_MAX_INTENTOS)
        nuevo = '0042'
        with patch('tienda.domicilios_services.secrets.randbelow', return_value=42):
            self.assertRedirects(self.client.post(despacho, {'accion': 'renovar_pin', 'nota': 'Cliente identificado'}), despacho)
        despues = anonimo.get(fragmento)
        self.assertContains(despues, f'<strong>{nuevo}</strong>')
        self.assertNotContains(despues, f'<strong>{codigo}</strong>')
        self.assertNotEqual(antes.context['reparto']['firma'], despues.context['reparto']['firma'])
        self.assertEqual(OperacionDomicilio.objects.get(accion='Código de entrega renovado').nota, 'Cliente identificado')
        self.entrar(self.u, self.a)
        self.assertContains(self.entregar(url, pin=codigo), 'Código incorrecto', status_code=400)
        self.assertRedirects(self.entregar(url, pin=nuevo), url)
        self.assertNotContains(anonimo.get(fragmento), 'Tu código de entrega')
        for nota in servicio.eventos.values_list('nota', flat=True):
            self.assertNotIn(codigo, nota)
            self.assertNotIn(nuevo, nota)
        call_command('enviar_avisos_domicilio')
        avisos = [aviso for aviso in mail.outbox if self.gerente.email in aviso.to]
        self.assertTrue(avisos)
        for aviso in avisos:
            self.assertNotIn(codigo, aviso.body)
            self.assertNotIn(nuevo, aviso.body)

    def test_aislamiento_entre_domiciliarios_y_empresas(self):
        _, servicio, url = self.servicio()
        self.entrar(self.u2, self.a)
        self.assertNotContains(self.client.get(self.portal), str(servicio.token))
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertEqual(self.client.post(url, {'estado': 'aceptado'}).status_code, 404)
        usuario_b = get_user_model().objects.create_user(username='repartidor-b', role='domiciliario', empresa=self.b)
        Domiciliario.objects.create(empresa=self.b, usuario=usuario_b)
        self.entrar(usuario_b, self.b)
        self.assertNotContains(self.client.get(self.portal), str(servicio.token))
        self.assertEqual(self.client.post(url, {'estado': 'aceptado'}).status_code, 404)
        servicio.refresh_from_db()
        self.assertEqual(servicio.estado, 'asignado')

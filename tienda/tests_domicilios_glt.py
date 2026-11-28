"""Pruebas de Domicilios GLT contra una base temporal y correo en memoria."""
from django.contrib.auth import get_user_model
from django.urls import reverse

from tienda import services
from tienda.domicilios_services import avanzar, asignar, cancelar, clave
from tienda.domicilios_models import ConfiguracionDomicilios, Domiciliario, NotificacionDomicilio, ServicioDomicilio, ZonaDomicilio
from tienda.forms import CheckoutForm
from tienda.models import PedidoOnline, TiendaConfig
from tienda.tests import DomiciliosBase


class DomiciliosGLTTests(DomiciliosBase):
    def setUp(self):
        super().setUp()
        self.config = ConfiguracionDomicilios.objects.create(
            empresa=self.a, activo=True, ciudad='Bogotá', direccion='Calle 10', correo=True)
        ZonaDomicilio.objects.create(configuracion=self.config, ciudad='Bogotá', barrio='Centro',
                                     clave_ciudad=clave('Bogotá'), clave_barrio='centro', tarifa=3000)
        model = get_user_model()
        self.u = model.objects.create_user(username='repartidor', password='Prueba-2026-GLT!',
                                           role='domiciliario', empresa=self.a, email='repartidor@example.test')
        self.d = Domiciliario.objects.create(empresa=self.a, usuario=self.u)
        self.enlace = lambda url: f'https://glt.example.test{url}'
        self.envio = self.datos(tipo_entrega='envio', ciudad_entrega='Bogotá', direccion_entrega='CL 20 10',
                                barrio_entrega='Centro', notas_cliente='Porteria principal', latitud_entrega='4.7', longitud_entrega='-74.1')

    def listo(self, clave_pedido):
        pedido, _ = services.crear_pedido(self.a, {self.pa_visible.producto_id:1}, self.envio, clave=clave_pedido)
        for estado in ('confirmado','en_preparacion','listo'):
            services.cambiar_estado(pedido.pk,self.a,estado,self.admin_a)
        return PedidoOnline.objects.get(pk=pedido.pk)

    def asignar(self,pedido):
        return asignar(empresa=self.a,pedido_id=pedido.pk,domiciliario_id=self.d.pk,
                       usuario=self.admin_a,enlace_base=self.enlace)

    def test_cobertura_recogida_y_preserva_checkout(self):
        cfg = TiendaConfig.objects.get(empresa=self.a)
        form = CheckoutForm(self.envio,config=cfg)
        self.assertTrue(form.is_valid(),form.errors)
        form = CheckoutForm({**self.envio,'barrio_entrega':'Otro'},config=cfg)
        self.assertFalse(form.is_valid())
        self.assertIn('ciudad_entrega',form.errors)
        ZonaDomicilio.objects.create(configuracion=self.config,ciudad='Cali',clave_ciudad='cali',clave_barrio='')
        form = CheckoutForm({**self.envio,'ciudad_entrega':'Cali','tipo_entrega':'recogida'},config=cfg)
        self.assertIn('tipo_entrega',form.errors)
        with self.assertRaises(services.TiendaError):
            services.crear_pedido(self.a,{self.pa_visible.producto_id:1},{**self.envio,'barrio_entrega':'Otro'})
        self.assertEqual(self.stock(self.pa_visible),3)

    def test_asignacion_estado_y_evidencia_protegida(self):
        pedido = self.listo('uno')
        segundo = self.listo('dos')
        servicio = self.asignar(pedido)
        self.assertEqual(servicio.tarifa,3000)
        self.assertEqual(NotificacionDomicilio.objects.count(),1)
        with self.assertRaises(ValueError):
            self.asignar(segundo)
        with self.assertRaises(services.TiendaError):
            services.cambiar_estado(pedido.pk,self.a,'entregado',self.admin_a)
        kwargs = dict(domiciliario=self.d, token=servicio.token, usuario=self.u, enlace_base=self.enlace)
        for estado in ('aceptado','hacia_tienda','recogido','hacia_cliente'):
            avanzar(estado=estado,**kwargs)
        pedido.refresh_from_db()
        self.assertEqual(pedido.estado,'enviado')
        with self.assertRaises(ValueError):
            avanzar(estado='entregado',**kwargs)
        evento=avanzar(estado='entregado',foto=b'jpeg',latitud='4.7',longitud='-74.1',**kwargs)
        pedido.refresh_from_db()
        self.assertEqual(pedido.estado,'entregado')
        self.assertEqual(self.stock(self.pa_visible),1)
        self.assertFalse(ServicioDomicilio.objects.get(pk=servicio.pk).abierto)
        url=reverse('tienda:domicilio_foto',args=[evento.pk])
        self.entrar(self.admin_b,self.b)
        self.assertEqual(self.client.get(url).status_code,404)
        self.entrar(self.u,self.a)
        self.assertEqual(self.client.get(url).status_code,200)
        self.assertContains(self.client.get(reverse('tienda:domiciliario_panel')),pedido.numero_display)
        self.assertRedirects(self.client.get(reverse('dashboard:index')),reverse('tienda:domiciliario_panel'))
        self.entrar(self.admin_a,self.a)
        self.assertContains(self.client.get(reverse('tienda:domicilios_panel')),'Historial reciente')
        self.assertContains(self.client.get(reverse('tienda:domicilio_asignacion',args=[pedido.pk])),'Ver fotografía')

    def test_cancelar_servicio_relibera_domiciliario_sin_cancelar_pedido(self):
        pedido = self.listo('otro')
        self.asignar(pedido)
        cancelar(empresa=self.a,pedido_id=pedido.pk,usuario=self.admin_a,enlace_base=self.enlace)
        self.assertEqual(PedidoOnline.objects.get(pk=pedido.pk).estado,'listo')
        self.assertTrue(self.asignar(pedido).abierto)


    def test_envio_de_aviso_con_correo_en_memoria(self):
        from django.core import mail
        from django.core.management import call_command
        pedido = self.listo('notificacion')
        self.asignar(pedido)
        call_command('enviar_avisos_domicilio')
        call_command('enviar_avisos_domicilio')
        self.assertEqual(len(mail.outbox),1)
        self.assertIn(pedido.numero_display,mail.outbox[0].subject)
        self.assertIn('https://glt.example.test/',mail.outbox[0].body)
        self.assertIsNotNone(NotificacionDomicilio.objects.get().enviada)

    def test_foto_requiere_ubicacion_y_se_convierte_a_jpeg(self):
        from io import BytesIO
        from PIL import Image
        from django.core.files.uploadedfile import SimpleUploadedFile
        from tienda.domicilios_views import EvidenciaForm
        contenido = BytesIO()
        Image.new('RGB',(24,24),color='red').save(contenido,format='PNG')
        datos = {'estado':'entregado'}
        def foto():
            return {'foto':SimpleUploadedFile('foto.png',contenido.getvalue(),content_type='image/png')}
        estados = (ServicioDomicilio.Estado.ENTREGADO,)
        sin_ubicacion = EvidenciaForm(datos,foto(),estados=estados)
        self.assertFalse(sin_ubicacion.is_valid())
        form = EvidenciaForm({**datos,'latitud':'4.7','longitud':'-74.1'},foto(),estados=estados)
        self.assertTrue(form.is_valid(),form.errors)
        self.assertEqual(form.cleaned_data['foto'][:2],b'\xff\xd8')

    def test_worker_reintento_tras_fallo(self):
        from unittest.mock import patch
        from django.core.management import call_command
        from django.utils import timezone
        self.asignar(self.listo('reintento'))
        ruta = 'tienda.management.commands.enviar_avisos_domicilio.enviar_aviso'
        with patch(ruta,side_effect=RuntimeError('Prueba de reconexión')):
            call_command('enviar_avisos_domicilio')
        aviso = NotificacionDomicilio.objects.get()
        self.assertEqual(aviso.intentos,1)
        self.assertIsNone(aviso.enviada)
        self.assertGreater(aviso.disponible_desde,timezone.now())
        NotificacionDomicilio.objects.filter(pk=aviso.pk).update(disponible_desde=timezone.now())
        with patch(ruta) as enviar:
            call_command('enviar_avisos_domicilio')
            call_command('enviar_avisos_domicilio')
            enviar.assert_called_once()
        aviso.refresh_from_db()
        self.assertEqual(aviso.intentos,2)
        self.assertIsNotNone(aviso.enviada)

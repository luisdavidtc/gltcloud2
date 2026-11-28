"""Fase 2 de Domicilios GLT: avisos por destinatario, seguimiento público y alertas del despachador."""
from django.contrib.auth import get_user_model
from django.core import mail
from django.core.management import call_command
from django.test import override_settings
from django.urls import reverse

from tienda import services
from tienda.domicilios_models import ConfiguracionDomicilios, Domiciliario, NotificacionDomicilio, ServicioDomicilio, ZonaDomicilio
from tienda.domicilios_services import alertas, asignar, avanzar, cancelar, clave, resolver_incidencia, seguimiento_publico
from tienda.models import PedidoOnline
from tienda.tests import DomiciliosBase


class Fase2Base(DomiciliosBase):
    def setUp(self):
        DomiciliosBase.setUp(self)
        self.config = ConfiguracionDomicilios.objects.create(
            empresa=self.a, activo=True, ciudad='Bogotá', direccion='Calle 10', correo=True)
        ZonaDomicilio.objects.create(configuracion=self.config, ciudad='Bogotá', barrio='Centro',
                                     clave_ciudad=clave('Bogotá'), clave_barrio='centro', tarifa=3000)
        modelo = get_user_model()
        self.admin_a.email = 'admin@example.test'
        self.admin_a.save()
        self.gerente = modelo.objects.create_user(username='gerente', password='x', role='gerente', empresa=self.a, email='gerente@example.test')
        modelo.objects.create_user(username='vendedor', password='x', role='vendedor', empresa=self.a, email='vendedor@example.test')
        modelo.objects.create_user(username='admin_b2', password='x', role='admin', empresa=self.b, email='admin_b@example.test')
        self.u = modelo.objects.create_user(username='repartidor', password='x', first_name='Carlos Andrés', last_name='Gómez',
                                            role='domiciliario', empresa=self.a, email='repartidor@example.test')
        self.d = Domiciliario.objects.create(empresa=self.a, usuario=self.u)
        self.u2 = modelo.objects.create_user(username='repartidor2', password='x', role='domiciliario', empresa=self.a, email='r2@example.test')
        self.d2 = Domiciliario.objects.create(empresa=self.a, usuario=self.u2)
        self.enlace = lambda url: f'https://glt.example.test{url}'
        self.envio = self.datos(tipo_entrega='envio', ciudad_entrega='Bogotá', direccion_entrega='CL 20 10', barrio_entrega='Centro',
                                notas_cliente='Portería', latitud_entrega='4.7', longitud_entrega='-74.1',
                                cliente_email='ana@example.test')

    def listo(self, clave_pedido, **extra):
        pedido, _ = services.crear_pedido(self.a, {self.pa_visible.producto_id: 1}, {**self.envio, **extra}, clave=clave_pedido)
        for estado in ('confirmado', 'en_preparacion', 'listo'):
            services.cambiar_estado(pedido.pk, self.a, estado, self.admin_a)
        return PedidoOnline.objects.get(pk=pedido.pk)

    def asignar(self, pedido, domiciliario=None):
        return asignar(empresa=self.a, pedido_id=pedido.pk, domiciliario_id=(domiciliario or self.d).pk,
                       usuario=self.admin_a, enlace_base=self.enlace)

    def avanzar(self, servicio, estado, **extra):
        return avanzar(domiciliario=servicio.domiciliario, token=servicio.token, estado=estado,
                       usuario=servicio.domiciliario.usuario, enlace_base=self.enlace, **extra)

    def hasta_recogido(self, servicio):
        for estado in ('aceptado', 'hacia_tienda', 'recogido'):
            self.avanzar(servicio, estado)

    def avisos(self, destinatario=None):
        qs = NotificacionDomicilio.objects.all()
        if destinatario:
            qs = qs.filter(destinatario=destinatario)
        return list(qs.order_by('pk').values_list('destinatario', 'canal', 'destino', 'evento__estado'))


class AvisosTests(Fase2Base):
    def test_asignacion_avisa_al_domiciliario_y_al_cliente_una_sola_vez(self):
        pedido = self.listo('a1')
        self.asignar(pedido)
        self.assertEqual(self.avisos(), [
            ('repartidor', 'correo', 'repartidor@example.test', 'asignado'),
            ('cliente', 'correo', 'ana@example.test', 'asignado'),
        ])
        self.asignar(pedido, self.d2)  # reasignación: el cliente no recibe un segundo «asignado»
        self.assertEqual(len(self.avisos('cliente')), 1)
        self.assertEqual([a[2] for a in self.avisos('repartidor')],
                         ['repartidor@example.test', 'repartidor@example.test', 'r2@example.test'])

    def test_el_domiciliario_no_recibe_avisos_de_sus_propios_cambios(self):
        servicio = self.asignar(self.listo('a2'))
        antes = NotificacionDomicilio.objects.count()
        self.avanzar(servicio, 'aceptado')
        self.avanzar(servicio, 'hacia_tienda')
        self.assertEqual(NotificacionDomicilio.objects.count(), antes)

    def test_rechazo_e_incidencia_avisan_a_administracion_y_no_a_vendedores_ni_a_otras_empresas(self):
        pedido = self.listo('a3')
        servicio = self.asignar(pedido)
        self.avanzar(servicio, 'rechazado')
        destinos = sorted(a[2] for a in self.avisos('despachador'))
        self.assertEqual(destinos, ['admin@example.test', 'gerente@example.test'])
        self.assertEqual(self.avisos('cliente')[-1][3], 'asignado')  # sin aviso de rechazo al cliente
        servicio = self.asignar(pedido)
        for estado in ('aceptado', 'hacia_tienda'):
            self.avanzar(servicio, estado)
        self.avanzar(servicio, 'incidencia', nota='Moto averiada')
        self.assertEqual(len(self.avisos('despachador')), 4)
        antes = NotificacionDomicilio.objects.count()
        resolver_incidencia(empresa=self.a, pedido_id=pedido.pk, usuario=self.admin_a, enlace_base=self.enlace)
        nuevos = list(NotificacionDomicilio.objects.order_by('pk')[antes:])
        self.assertEqual([(n.destinatario, n.destino) for n in nuevos], [('repartidor', 'repartidor@example.test')])

    def test_entrega_avisa_al_cliente_en_camino_y_entregado_sin_repetir_tras_una_incidencia(self):
        pedido = self.listo('a4')
        servicio = self.asignar(pedido)
        self.hasta_recogido(servicio)
        self.avanzar(servicio, 'hacia_cliente')
        self.avanzar(servicio, 'incidencia', nota='Lluvia fuerte')
        resolver_incidencia(empresa=self.a, pedido_id=pedido.pk, usuario=self.admin_a, enlace_base=self.enlace)
        self.avanzar(servicio, 'entregado', foto=b'x', latitud='4.7', longitud='-74.1')
        self.assertEqual([a[3] for a in self.avisos('cliente')], ['asignado', 'hacia_cliente', 'entregado'])
        despacho = self.avisos('despachador')
        self.assertEqual(sorted({a[3] for a in despacho}), ['entregado', 'incidencia'])

    def test_cancelar_avisa_al_domiciliario_pero_no_al_cliente(self):
        pedido = self.listo('a5')
        self.asignar(pedido)
        cancelar(empresa=self.a, pedido_id=pedido.pk, usuario=self.admin_a, enlace_base=self.enlace)
        self.assertEqual(self.avisos()[-1], ('repartidor', 'correo', 'repartidor@example.test', 'cancelado'))
        self.assertEqual(len(self.avisos('cliente')), 1)

    def test_los_interruptores_de_la_configuracion_se_respetan(self):
        self.config.correo = False
        self.config.save()
        self.asignar(self.listo('a6'))
        self.assertEqual(NotificacionDomicilio.objects.count(), 0)

    def test_whatsapp_del_cliente_solo_con_plantilla_configurada(self):
        self.config.whatsapp = True
        self.config.save()
        self.asignar(self.listo('a7'))
        self.assertEqual([a for a in self.avisos() if a[1] == 'whatsapp'], [])
        with override_settings(DOMICILIOS_WHATSAPP_PLANTILLA_CLIENTE='seguimiento_cliente'):
            otro = self.listo('a8')
            self.asignar(otro, self.d2)
        self.assertIn(('cliente', 'whatsapp', '3001234567', 'asignado'), self.avisos())

    def test_sin_correo_del_cliente_no_hay_aviso_de_correo_para_el_cliente(self):
        self.asignar(self.listo('a9', cliente_email=''))
        self.assertEqual(self.avisos('cliente'), [])

    def test_textos_y_envio_real_por_correo(self):
        pedido = self.listo('b1')
        servicio = self.asignar(pedido)
        self.avanzar(servicio, 'rechazado')
        servicio = self.asignar(pedido)
        for estado in ('aceptado', 'hacia_tienda'):
            self.avanzar(servicio, estado)
        self.avanzar(servicio, 'incidencia', nota='Moto averiada')
        for _ in range(3):
            call_command('enviar_avisos_domicilio')
        self.assertEqual(NotificacionDomicilio.objects.filter(enviada__isnull=True).count(), 0)
        enlace_publico = reverse('tienda_publica:pedido', args=[self.a.slug, pedido.token])
        cliente = [m for m in mail.outbox if m.to == ['ana@example.test']]
        self.assertEqual(len(cliente), 1)
        self.assertIn(f'Tu pedido {pedido.numero_display} ya tiene domiciliario', cliente[0].subject)
        self.assertIn('Hola Juan,', cliente[0].body)
        self.assertIn(enlace_publico, cliente[0].body)
        despacho = [m for m in mail.outbox if m.to == ['admin@example.test']]
        self.assertEqual(len(despacho), 2)
        incidencia = [m for m in despacho if 'Incidencia' in m.subject][0]
        self.assertIn('Nota: Moto averiada', incidencia.body)
        self.assertIn(reverse('tienda:domicilio_asignacion', args=[pedido.pk]), incidencia.body)
        self.assertIn('Carlos Andrés', incidencia.body)


class SeguimientoPublicoTests(Fase2Base):
    def url(self, pedido, nombre='pedido'):
        return reverse(f'tienda_publica:{nombre}', args=[self.a.slug, pedido.token])

    def test_el_cliente_ve_el_avance_hasta_la_entrega_sin_datos_internos(self):
        pedido = self.listo('c1')
        html = self.client.get(self.url(pedido)).content.decode()
        self.assertIn('Estamos asignando un domiciliario', html)
        self.assertIn('data-refrescar', html)
        servicio = self.asignar(pedido)
        html = self.client.get(self.url(pedido)).content.decode()
        self.assertIn('Ya tienes domiciliario asignado', html)
        self.assertIn('Domiciliario: Carlos.', html)
        self.assertNotIn('Gómez', html)
        self.assertNotIn('repartidor@example.test', html)
        self.hasta_recogido(servicio)
        self.avanzar(servicio, 'hacia_cliente')
        self.avanzar(servicio, 'incidencia', nota='Secreto interno de la moto')
        html = self.client.get(self.url(pedido, 'pedido_reparto')).content.decode()
        self.assertIn('contratiempo', html)
        self.assertNotIn('Secreto interno', html)
        resolver_incidencia(empresa=self.a, pedido_id=pedido.pk, usuario=self.admin_a, enlace_base=self.enlace)
        self.avanzar(servicio, 'entregado', foto=b'x', latitud='4.7', longitud='-74.1')
        html = self.client.get(self.url(pedido)).content.decode()
        self.assertIn('Tu pedido fue entregado', html)
        self.assertIn('data-estado-pedido', html)
        self.assertIn('data-estado="Entregado"', self.client.get(self.url(pedido, 'pedido_reparto')).content.decode())
        self.assertIn('data-finalizado', html)
        self.assertNotIn('Esta información se actualiza sola', html)

    def test_tras_un_rechazo_vuelve_a_asignando_y_el_fragmento_cambia_de_firma(self):
        pedido = self.listo('c2')
        servicio = self.asignar(pedido)
        firma_asignado = seguimiento_publico(PedidoOnline.objects.get(pk=pedido.pk))['firma']
        self.avanzar(servicio, 'rechazado')
        datos = seguimiento_publico(PedidoOnline.objects.get(pk=pedido.pk))
        self.assertEqual(datos['mensaje'], 'Tu pedido está listo. Estamos asignando un domiciliario.')
        self.assertEqual(datos['domiciliario'], '')
        self.assertNotEqual(datos['firma'], firma_asignado)

    def test_no_aplica_a_recogida_ni_con_el_modulo_apagado_ni_en_otra_empresa(self):
        recogida, _ = services.crear_pedido(self.a, {self.pa_visible.producto_id: 1}, self.datos(ciudad_entrega='Bogotá'), clave='c3')
        self.assertNotIn('tituloReparto', self.client.get(self.url(recogida)).content.decode())
        self.assertNotIn('data-refrescar', self.client.get(self.url(recogida)).content.decode())
        pedido = self.listo('c4')
        self.assertIsNotNone(seguimiento_publico(pedido))
        self.assertEqual(self.client.get(reverse('tienda_publica:pedido_reparto', args=[self.b.slug, pedido.token])).status_code, 404)
        self.config.activo = False
        self.config.save()
        self.assertIsNone(seguimiento_publico(pedido))
        self.assertNotIn('tituloReparto', self.client.get(self.url(pedido, 'pedido_reparto')).content.decode())

    def test_pedido_pendiente_no_muestra_reparto_pero_si_el_contenedor_para_enterarse_despues(self):
        pedido, _ = services.crear_pedido(self.a, {self.pa_visible.producto_id: 1}, self.envio, clave='c5')
        html = self.client.get(self.url(pedido)).content.decode()
        self.assertNotIn('tituloReparto', html)
        self.assertIn('data-refrescar', html)
        respuesta = self.client.get(self.url(pedido, 'pedido_reparto'))
        self.assertEqual(respuesta['Cache-Control'], 'no-store')


class AlertasTests(Fase2Base):
    def test_alertas_incluye_incidencias_y_envios_sin_domiciliario(self):
        vacio = alertas(self.a)
        self.assertEqual((vacio['total'], vacio['firma']), (0, ''))
        con_incidencia = self.listo('d1')
        sin_asignar = self.listo('d2')
        rechazado = self.listo('d3')
        servicio = self.asignar(con_incidencia)
        for estado in ('aceptado', 'hacia_tienda'):
            self.avanzar(servicio, estado)
        self.avanzar(servicio, 'incidencia', nota='Pinchazo')
        self.avanzar(self.asignar(rechazado, self.d2), 'rechazado')
        datos = alertas(self.a)
        self.assertEqual([s.pedido_id for s in datos['incidencias']], [con_incidencia.pk])
        self.assertEqual({p.pk: p.rechazado for p in datos['por_asignar']}, {sin_asignar.pk: False, rechazado.pk: True})
        self.assertEqual(datos['total'], 3)
        self.assertEqual(alertas(self.b)['total'], 0)

    def test_endpoint_y_panel_muestran_las_alertas_con_permisos(self):
        pedido = self.listo('d4')
        self.entrar(self.admin_a, self.a)
        respuesta = self.client.get(reverse('tienda:domicilios_alertas'))
        self.assertContains(respuesta, pedido.numero_display)
        self.assertContains(respuesta, 'sin domiciliario')
        self.assertContains(respuesta, f'data-firma="p{pedido.pk}"')
        self.assertContains(self.client.get(reverse('tienda:domicilios_panel')), 'Requiere atención')
        self.entrar(self.u, self.a)
        self.assertRedirects(self.client.get(reverse('tienda:domicilios_alertas')), reverse('tienda:domiciliario_panel'),
                             fetch_redirect_response=False)
        self.client.logout()
        self.assertEqual(self.client.get(reverse('tienda:domicilios_alertas')).status_code, 302)

    def test_alertas_no_incluye_pedidos_con_pago_en_linea_sin_aprobar(self):
        pedido = self.listo('d5')
        PedidoOnline.objects.filter(pk=pedido.pk).update(medio_pago=services.MEDIO_EN_LINEA, estado_pago='pendiente')
        self.assertEqual(alertas(self.a)['total'], 0)
        PedidoOnline.objects.filter(pk=pedido.pk).update(estado_pago='aprobado')
        self.assertEqual(alertas(self.a)['total'], 1)


class PortalRefrescoTests(Fase2Base):
    def test_portal_y_servicio_exponen_firma_para_el_refresco(self):
        self.entrar(self.u, self.a)
        html = self.client.get(reverse('tienda:domiciliario_panel')).content.decode()
        self.assertIn('data-total="0"', html)
        self.assertIn('data-sonido', html)
        self.assertIn('js/domicilios_refresco.js', html)
        servicio = self.asignar(self.listo('e1'))
        html = self.client.get(reverse('tienda:domiciliario_panel')).content.decode()
        self.assertIn('data-total="1"', html)
        self.assertIn(f'data-firma="{servicio.pk}:asignado:1"', html)
        detalle = self.client.get(reverse('tienda:domiciliario_servicio', args=[servicio.token])).content.decode()
        self.assertIn('data-modo="aviso"', detalle)
        self.assertIn('data-firma="asignado:1"', detalle)
        self.avanzar(servicio, 'rechazado')
        html = self.client.get(reverse('tienda:domiciliario_panel')).content.decode()
        self.assertIn('data-total="0"', html)

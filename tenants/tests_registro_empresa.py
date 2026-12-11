from datetime import timedelta
from unittest.mock import patch
from urllib.parse import urlsplit

from django.core import mail, signing
from django.db import IntegrityError
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from accounts.models import CustomUser
from platform_admin.models import ConsentimientoAceptado, EmpresaModulo, Modulo, RegistroAuditoria

from .models import Empresa, Plan, RegistroEmpresaPendiente, Suscripcion
from .registro_views import MENSAJE_RECIBIDO, SAL_VERIFICACION, VIGENCIA_ENLACE


@override_settings(EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend', LANGUAGE_CODE='es')
class RegistroEmpresaTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.plan = Plan.objects.get(codigo='prueba')
        municipal, _ = Modulo.objects.get_or_create(
            codigo='gestion_municipal', defaults={'nombre': 'Gestión municipal'},
        )
        nomina, _ = Modulo.objects.get_or_create(codigo='nomina', defaults={'nombre': 'Nómina'})
        cls.plan.modulos.add(municipal, nomina, Modulo.objects.get(codigo='ventas'))

    def setUp(self):
        self.url = reverse('tenants_registro:inicio')
        self.datos = {
            'nombre_comercial': 'Taller del Norte', 'nit': 'AB-900.123', 'ciudad': 'Bogotá',
            'telefono': '5551234', 'nombres': 'Liliana', 'apellidos': 'Ramírez',
            'usuario': 'liliana-taller', 'correo': 'duena@example.com',
            'password': 'Una frase segura! 891', 'confirmacion': 'Una frase segura! 891',
            'motivos': ['ventas', 'contabilidad'], 'detalles': 'Facturar y llevar libros',
            'terminos': 'on', 'tratamiento': 'on',
        }

    def alta(self, **datos):
        with self.captureOnCommitCallbacks(execute=True):
            return self.client.post(self.url, {**self.datos, **datos}, REMOTE_ADDR='192.0.2.18')

    def enlace(self):
        enlace = next(line for line in mail.outbox[-1].body.splitlines() if line.startswith('http'))
        return urlsplit(enlace).path

    def modulos(self, empresa):
        return set(EmpresaModulo.objects.filter(empresa=empresa, activo=True).values_list(
            'modulo__codigo', flat=True,
        ))

    def codigo(self):
        linea = next(line for line in mail.outbox[-1].body.splitlines() if line.startswith('Tu código'))
        return linea.split()[-1].rstrip('.')

    def test_alta_publica_verificacion_y_login(self):
        self.assertContains(self.client.get(reverse('accounts:login')), 'Registrar empresa')
        self.assertContains(self.client.get(self.url), '¿Para qué necesitas el sistema?')
        self.assertContains(self.alta(), MENSAJE_RECIBIDO)
        solicitud = RegistroEmpresaPendiente.objects.get()
        empresa = solicitud.empresa
        usuario = solicitud.propietario
        self.assertEqual(solicitud.motivos, ['ventas', 'contabilidad'])
        self.assertEqual(solicitud.detalles, self.datos['detalles'])
        self.assertEqual(usuario.role, CustomUser.Roles.ADMIN)
        self.assertTrue(usuario.es_dueno)
        self.assertEqual(usuario.empresa, empresa)
        self.assertFalse(usuario.debe_cambiar_password)
        self.assertTrue(usuario.check_password(self.datos['password']))
        self.assertFalse(usuario.is_active)
        self.assertEqual(empresa.estado, Empresa.Estado.SUSPENDIDA)
        self.assertEqual(self.modulos(empresa), {'ventas', 'inventario', 'clientes', 'caja', 'contabilidad'})
        self.assertFalse(empresa.modulos_activos.filter(modulo__codigo='gestion_municipal').exists())
        self.assertEqual(
            set(ConsentimientoAceptado.objects.filter(empresa=empresa, usuario=usuario).values_list(
                'tipo', 'direccion_ip',
            )),
            {('terminos', '192.0.2.18'), ('tratamiento_datos', '192.0.2.18')},
        )
        self.assertEqual(RegistroAuditoria.objects.get(empresa=empresa).valor_nuevo['origen'], 'autoregistro')
        suscripcion = empresa.suscripciones.get()
        self.assertEqual(suscripcion.plan, self.plan)
        self.assertEqual(suscripcion.estado, Suscripcion.Estado.PRUEBA)
        self.assertEqual(suscripcion.fecha_fin - suscripcion.fecha_inicio, timedelta(days=30))

        login = reverse('accounts:login')
        panel = reverse('dashboard:index')
        for identificador in (usuario.username, usuario.email):
            self.client.post(login, {'identificador': identificador, 'password': self.datos['password']})
            self.assertNotIn('_auth_user_id', self.client.session)
        self.assertEqual(self.client.get(panel).status_code, 302)

        enlace = self.enlace()
        codigo = self.codigo()
        self.assertRegex(codigo, r'^[0-9]{6}$')
        self.assertEqual(mail.outbox[0].to, [usuario.email])
        self.assertContains(self.client.get(enlace), 'Verificar correo')
        usuario.refresh_from_db()
        self.assertFalse(usuario.is_active)
        self.assertEqual(self.client.post(enlace, {'password': 'otra contraseña', 'codigo': codigo}).status_code, 400)
        codigo_errado = '000001' if codigo == '000000' else '000000'
        self.assertEqual(self.client.post(enlace, {'password': self.datos['password'], 'codigo': codigo_errado}).status_code, 400)
        self.assertContains(self.client.post(enlace, {'password': self.datos['password'], 'codigo': codigo}), 'Correo verificado')
        solicitud.refresh_from_db()
        empresa.refresh_from_db()
        usuario.refresh_from_db()
        self.assertTrue(usuario.is_active)
        self.assertEqual(empresa.estado, Empresa.Estado.PRUEBA)
        self.assertIsNotNone(solicitud.verificado_en)
        self.assertEqual(self.client.post(enlace, {'password': self.datos['password'], 'codigo': codigo}).status_code, 400)

        for identificador in (usuario.username, usuario.email):
            self.assertRedirects(
                self.client.post(login, {'identificador': identificador, 'password': self.datos['password']}),
                panel, fetch_redirect_response=False,
            )
            self.assertRedirects(self.client.get(self.url), panel, fetch_redirect_response=False)
            self.client.logout()

        self.client.force_login(usuario)
        instante_posterior = suscripcion.fecha_fin + timedelta(seconds=1)
        with patch('tenants.middleware.timezone', wraps=timezone) as reloj:
            reloj.now.return_value = instante_posterior
            self.assertRedirects(
                self.client.get(panel), reverse('tenants:licencia_vencida'), fetch_redirect_response=False,
            )
        suscripcion.refresh_from_db()
        self.assertEqual(suscripcion.estado, Suscripcion.Estado.VENCIDA)

    def test_duplicados_sin_revelar_identidad(self):
        respuesta = self.alta()
        duplicado_nit = self.alta(nit=self.datos['nit'].lower(), usuario='otra', correo='otra@example.com')
        duplicado_correo = self.alta(nit='OTRO-NIT', usuario='otra', correo=self.datos['correo'].upper())
        self.assertEqual(respuesta.content, duplicado_nit.content)
        self.assertEqual(respuesta.content, duplicado_correo.content)
        self.assertEqual(RegistroEmpresaPendiente.objects.count(), 1)
        self.assertEqual(len(mail.outbox), 1)
        self.assertFalse(Empresa.objects.filter(nit='OTRO-NIT').exists())

    def test_reparaciones_solas_y_lista_blanca(self):
        self.assertContains(self.alta(motivos=['reparaciones', 'gestion_municipal']), 'opción válida')
        self.assertContains(self.alta(motivos=[]), 'Este campo es obligatorio')
        self.assertContains(self.alta(motivos=['reparaciones']), MENSAJE_RECIBIDO)
        empresa = RegistroEmpresaPendiente.objects.get().empresa
        self.assertEqual(self.modulos(empresa), {'reparaciones'})
        self.assertFalse(empresa.modulos_activos.exclude(modulo__codigo='reparaciones').exists())

    def test_honeypot_y_limite_ip(self):
        for _ in range(5):
            self.assertContains(self.alta(sitio_web='bot'), MENSAJE_RECIBIDO)
        self.assertEqual(self.alta().status_code, 429)
        self.assertFalse(RegistroEmpresaPendiente.objects.exists())
        self.assertFalse(hasattr(mail, 'outbox') and mail.outbox)

    def test_validacion_de_password_y_consentimiento(self):
        self.assertContains(self.alta(confirmacion='otra'), 'Las contraseñas no coinciden')
        self.assertContains(self.alta(password='123', confirmacion='123'), 'demasiado corta')
        self.assertContains(self.alta(terminos=''), 'Este campo es obligatorio')
        self.assertFalse(RegistroEmpresaPendiente.objects.exists())

    def test_firma_invalida_o_vencida(self):
        self.alta()
        ruta = self.enlace().rstrip('/') + 'x/'
        self.assertEqual(self.client.get(ruta).status_code, 400)
        ahora = timezone.now().timestamp()
        with patch('django.core.signing.time.time', return_value=ahora - VIGENCIA_ENLACE - 1):
            token = signing.dumps(str(RegistroEmpresaPendiente.objects.get().pk), salt=SAL_VERIFICACION)
        ruta = reverse('tenants_registro:verificar', kwargs={'token': token})
        self.assertEqual(self.client.post(ruta, {'password': self.datos['password']}).status_code, 400)
        self.assertFalse(RegistroEmpresaPendiente.objects.get().propietario.is_active)

    def test_codigo_vencido(self):
        ahora = timezone.now().timestamp()
        with patch('django.core.signing.time.time', return_value=ahora - 901):
            self.alta()
        respuesta = self.client.post(self.enlace(), {
            'password': self.datos['password'], 'codigo': self.codigo(),
        })
        self.assertEqual(respuesta.status_code, 400)
        self.assertFalse(RegistroEmpresaPendiente.objects.get().propietario.is_active)

    def test_enlace_anterior_sigue_vigente(self):
        self.alta()
        token = signing.dumps(str(RegistroEmpresaPendiente.objects.get().pk), salt=SAL_VERIFICACION)
        ruta = reverse('tenants_registro:verificar', kwargs={'token': token})
        respuesta = self.client.post(ruta, {'password': self.datos['password']})
        self.assertContains(respuesta, 'Correo verificado')

    def test_reenvio_para_dueno_pendiente(self):
        self.alta()
        self.alta()
        self.assertEqual(len(mail.outbox), 2)
        self.assertEqual(RegistroEmpresaPendiente.objects.count(), 1)

    def test_superadmin_con_plan_y_password_temporal(self):
        admin = CustomUser.objects.create_superuser('plataforma', 'plataforma@example.com', 'Clave 12345!')
        self.client.force_login(admin)
        self.assertRedirects(
            self.client.get(self.url), reverse('platform_admin:dashboard'), fetch_redirect_response=False,
        )
        respuesta = self.client.post(reverse('platform_admin:empresa_create'), {
            'nombre_comercial': 'Alta asistida', 'nit': 'MANUAL-1', 'pais': 'Colombia',
            'moneda': 'COP', 'zona_horaria': 'America/Bogota', 'plan': self.plan.pk,
            'admin_username': 'asistido', 'admin_first_name': 'Juan', 'admin_email': 'asistido@example.com',
        })
        empresa = Empresa.objects.get(nit='MANUAL-1')
        self.assertRedirects(
            respuesta, reverse('platform_admin:empresa_created', kwargs={'pk': empresa.pk}),
            fetch_redirect_response=False,
        )
        sesion = self.client.session['empresa_creada_credenciales']
        propietario = CustomUser.objects.get(username='asistido')
        self.assertTrue(propietario.check_password(sesion['password_temporal']))
        self.assertTrue(propietario.is_active)
        self.assertTrue(propietario.debe_cambiar_password)
        self.assertTrue(propietario.es_dueno)
        self.assertEqual(self.modulos(empresa), {'ventas', 'inventario', 'clientes', 'caja'})
        self.assertFalse(empresa.modulos_activos.filter(modulo__codigo='gestion_municipal').exists())
        suscripcion = empresa.suscripciones.get()
        self.assertEqual(suscripcion.fecha_fin - suscripcion.fecha_inicio, timedelta(days=30))
        auditoria = RegistroAuditoria.objects.get(empresa=empresa)
        self.assertEqual(auditoria.valor_nuevo['origen'], 'superadmin')
        self.assertEqual(auditoria.usuario, admin)
        self.assertFalse(RegistroEmpresaPendiente.objects.filter(empresa=empresa).exists())


    def test_superadmin_sin_plan_con_confirmacion(self):
        admin = CustomUser.objects.create_superuser('plataforma', 'plataforma@example.com', 'Clave 12345!')
        self.client.force_login(admin)
        url = reverse('platform_admin:empresa_create')
        datos = {
            'nombre_comercial': 'Alta sin plan', 'nit': 'MANUAL-2', 'pais': 'Colombia',
            'moneda': 'COP', 'zona_horaria': 'America/Bogota',
            'admin_username': 'sinplan', 'admin_first_name': 'Ana', 'admin_email': 'sinplan@example.com',
        }
        self.assertEqual(self.client.post(url, datos).status_code, 200)
        self.assertFalse(Empresa.objects.filter(nit='MANUAL-2').exists())
        respuesta = self.client.post(url, {**datos, 'confirmar_sin_modulos': 'on'})
        self.assertEqual(respuesta.status_code, 302)
        empresa = Empresa.objects.get(nit='MANUAL-2')
        self.assertFalse(empresa.suscripciones.exists())
        self.assertFalse(empresa.modulos_activos.exists())

    def test_service_revierte_alta_si_falla_auditoria(self):
        with patch('tenants.services.RegistroAuditoria.objects.create', side_effect=IntegrityError):
            self.assertContains(self.alta(), MENSAJE_RECIBIDO)
        self.assertFalse(Empresa.objects.filter(nit=self.datos['nit']).exists())
        self.assertFalse(CustomUser.objects.filter(username=self.datos['usuario']).exists())
        self.assertFalse(RegistroEmpresaPendiente.objects.exists())
        self.assertFalse(hasattr(mail, 'outbox') and mail.outbox)

    def test_superadmin_no_activa_dependencias_si_el_plan_no_incluye_ventas(self):
        plan = Plan.objects.create(codigo='basico', duracion_prueba_dias=0)
        plan.modulos.set(Modulo.objects.filter(codigo__in=['contabilidad', 'inventario', 'gestion_municipal']))
        admin = CustomUser.objects.create_superuser('plataforma', 'plataforma@example.com', 'Clave 12345!')
        self.client.force_login(admin)
        respuesta = self.client.post(reverse('platform_admin:empresa_create'), {
            'nombre_comercial': 'Alta contable', 'nit': 'MANUAL-3', 'pais': 'Colombia',
            'moneda': 'COP', 'zona_horaria': 'America/Bogota', 'plan': plan.pk,
            'admin_username': 'contable', 'admin_first_name': 'Ana', 'admin_email': 'contable@example.com',
        })
        self.assertEqual(respuesta.status_code, 302)
        empresa = Empresa.objects.get(nit='MANUAL-3')
        self.assertEqual(self.modulos(empresa), {'contabilidad'})
        self.assertIsNone(empresa.suscripciones.get().fecha_fin)

    @patch.dict('os.environ', {
        'VERCEL': '1', 'COTIZACIONES_FROM_EMAIL': 'glt@example.com',
        'COTIZACIONES_GMAIL_CLIENT_ID': 'prueba',
        'COTIZACIONES_GMAIL_CLIENT_SECRET': 'prueba',
        'COTIZACIONES_GMAIL_REFRESH_TOKEN': 'prueba',
    })
    def test_alta_en_vercel_usa_gmail_con_autorizacion_configurada(self):
        with patch('tenants.registro_views.enviar_gmail') as gmail:
            self.assertContains(self.alta(), MENSAJE_RECIBIDO)
        correo = gmail.call_args.args[0]
        self.assertEqual(correo.to, [self.datos['correo']])
        self.assertEqual(correo.from_email, 'glt@example.com')
        self.assertIn('Tu código de verificación', correo.body)

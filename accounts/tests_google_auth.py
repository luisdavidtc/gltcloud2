from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from django.test import TestCase, override_settings
from django.urls import reverse

from tenants.models import Empresa, RegistroEmpresaPendiente, Suscripcion
from .models import CustomUser


@override_settings(GOOGLE_CLIENT_ID='test', GOOGLE_CLIENT_SECRET='test',
                   GOOGLE_REDIRECT_URI='https://testserver/cuentas/google/callback/')
class GoogleTests(TestCase):
    def setUp(self):
        self.empresa = Empresa.objects.create(nombre_comercial='Taller', nit='9001', estado='activa')
        self.user = CustomUser.objects.create_user(username='ana', email='Ana@gmail.com', empresa=self.empresa)
        self.url = reverse('accounts:google_registro')
        self.datos = dict(nombre_comercial='Taller', nit='9002', ciudad='Cali', telefono='5551234',
                          nombres='Eva', apellidos='Díaz', usuario='eva', correo='ana@gmail.com',
                          password='Una frase segura! 891', confirmacion='Una frase segura! 891',
                          motivos=['ventas'], terminos='on', tratamiento='on')

    def callback(self, email='ana@gmail.com', **extra):
        perfil = dict(email=email, sub='123', given_name='Eva', family_name='Díaz', email_verified=True)
        perfil.update(extra)
        with patch('accounts.google_auth.cliente') as cliente:
            cliente.return_value.authorize_access_token.return_value = {'id_token': 'test', 'userinfo': perfil}
            return self.client.get(reverse('accounts:google_callback'), {'state': 's', 'code': 'c'}, secure=True)

    def test_inicio_y_estado_invalido(self):
        metadata = {'authorization_endpoint': 'https://accounts.google.com/o/oauth2/v2/auth'}
        with patch('authlib.integrations.django_client.DjangoOAuth2App.load_server_metadata', return_value=metadata):
            r = self.client.post(reverse('accounts:google_inicio'), secure=True)
            params = parse_qs(urlsplit(r.url).query)
            self.assertTrue(params['nonce'] and params['state'])
            self.assertEqual(params['code_challenge_method'], ['S256'])
            r = self.client.get(reverse('accounts:google_callback'), {'state': 'otro', 'code': 'c'}, secure=True)
            self.assertEqual(r.url, reverse('accounts:login'))

    def test_existente(self):
        self.callback()
        self.assertEqual(self.client.session['empresa_activa_id'], self.empresa.pk)

    def test_denegados(self):
        self.callback(email_verified=False)
        self.assertNotIn('_auth_user_id', self.client.session)
        for active, admin, estado in [(False, False, 'activa'), (True, True, 'activa'), (True, False, 'suspendida')]:
            self.user.is_active, self.user.is_superuser = active, admin
            self.user.save()
            self.empresa.estado = estado
            self.empresa.save()
            self.assertEqual(self.callback().url, reverse('accounts:login'))
            self.assertNotIn('_auth_user_id', self.client.session)
            self.assertNotIn('google_alta', self.client.session)

    def test_externo_requiere_codigo(self):
        self.user.email = 'ana@example.org'
        self.user.save()
        with patch('accounts.otp_login.generar_y_enviar_codigo') as enviar:
            self.assertEqual(self.callback(self.user.email).url, reverse('accounts:login_verificar'))
            enviar.assert_called_once()
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_abandono(self):
        antes = Empresa.objects.count(), CustomUser.objects.count(), Suscripcion.objects.count()
        self.assertEqual(self.callback('eva@gmail.com').url, self.url)
        pagina = self.client.get(self.url, secure=True)
        self.assertContains(pagina, 'Termina de registrar tu empresa')
        self.assertContains(pagina, 'eva@gmail.com')
        self.assertTrue(pagina.context['form'].fields['correo'].disabled)
        self.assertEqual(antes, (Empresa.objects.count(), CustomUser.objects.count(), Suscripcion.objects.count()))

    def test_alta_ignora_correo_alterado(self):
        self.callback('eva@gmail.com')
        self.client.post(self.url, self.datos, secure=True)
        user = CustomUser.objects.get(email='eva@gmail.com')
        self.assertTrue(user.is_active and user.empresa.esta_activa)
        self.assertNotEqual(user.empresa_id, self.empresa.pk)
        self.assertEqual(self.client.session['empresa_activa_id'], user.empresa_id)
        self.assertEqual(Suscripcion.objects.get(empresa=user.empresa).estado, 'prueba')
        self.assertIsNotNone(RegistroEmpresaPendiente.objects.get(propietario=user).verificado_en)

    def test_nit_ocupado_y_rollback(self):
        self.callback('eva@gmail.com')
        self.client.post(self.url, dict(self.datos, nit=self.empresa.nit), secure=True)
        self.assertNotIn('_auth_user_id', self.client.session)
        with patch('tenants.registro_views._verificar_solicitud', return_value=False) as activar:
            self.client.post(self.url, self.datos, secure=True)
            activar.assert_called_once()
        self.assertFalse(CustomUser.objects.filter(email='eva@gmail.com').exists())
        self.assertFalse(Empresa.objects.filter(nit='9002').exists())

    def test_selector_excluye_suspendida(self):
        from tenants.models import EmpresaAcceso
        for nit, estado in [('9003', 'activa'), ('9004', 'suspendida')]:
            empresa = Empresa.objects.create(nombre_comercial=nit, nit=nit, estado=estado)
            EmpresaAcceso.objects.create(usuario=self.user, empresa=empresa)
        url = reverse('accounts:login_seleccionar_empresa')
        self.assertEqual(self.callback().url, url)
        respuesta = self.client.post(url, {'empresa_id': empresa.pk}, secure=True)
        self.assertEqual(respuesta.status_code, 200)
        self.assertNotIn(empresa, respuesta.context['empresas'])
        self.assertNotEqual(self.client.session.get('empresa_activa_id'), empresa.pk)

    def test_correo_ambiguo(self):
        CustomUser.objects.create_user(username='otra', email='ana@gmail.com', empresa=self.empresa)
        self.assertEqual(self.callback().url, reverse('accounts:login'))
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_registro_caducado(self):
        self.callback('eva@gmail.com')
        with patch('accounts.views_google.time', return_value=10**10):
            respuesta = self.client.post(self.url, self.datos, secure=True)
        self.assertEqual(respuesta.url, reverse('accounts:login'))
        self.assertFalse(Empresa.objects.filter(nit='9002').exists())

    @override_settings(GOOGLE_CLIENT_SECRET='')
    def test_sin_configuracion(self):
        pagina = self.client.get(reverse('accounts:login'), secure=True)
        self.assertNotContains(pagina, 'Continuar con Google')
        self.assertContains(pagina, 'name="password"')
        self.assertEqual(self.callback().url, reverse('accounts:login'))

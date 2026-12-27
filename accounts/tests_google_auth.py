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
        self.url = reverse('tenants_registro:inicio')
        self.datos = dict(nombre_comercial='Taller', nit='9002', ciudad='Cali', telefono='5551234',
                          nombres='Eva', apellidos='Díaz', usuario='eva', correo='ana@gmail.com',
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
        self.assertNotContains(pagina, 'type="password"')
        self.assertContains(pagina, 'value="Eva"')
        self.assertContains(pagina, 'value="Díaz"')
        self.assertTrue(pagina.context['form'].fields['correo'].disabled)
        self.assertEqual(antes, (Empresa.objects.count(), CustomUser.objects.count(), Suscripcion.objects.count()))

    def test_alta_ignora_correo_alterado(self):
        self.callback('eva@gmail.com')
        self.datos['alta_google'] = self.client.session['google_alta']['flujo']
        self.client.post(self.url, self.datos, secure=True)
        user = CustomUser.objects.get(email='eva@gmail.com')
        self.assertFalse(user.has_usable_password())
        self.assertTrue(user.is_active and user.empresa.esta_activa)
        self.assertNotEqual(user.empresa_id, self.empresa.pk)
        self.assertEqual(self.client.session['empresa_activa_id'], user.empresa_id)
        self.assertEqual(Suscripcion.objects.get(empresa=user.empresa).estado, 'prueba')
        self.assertIsNotNone(RegistroEmpresaPendiente.objects.get(propietario=user).verificado_en)

    def test_nit_ocupado_y_rollback(self):
        self.callback('eva@gmail.com')
        self.datos['alta_google'] = self.client.session['google_alta']['flujo']
        self.client.post(self.url, dict(self.datos, nit=self.empresa.nit), secure=True)
        self.assertNotIn('_auth_user_id', self.client.session)
        from tenants.services import IdentidadDuplicada
        with patch('tenants.registro_views._activar', side_effect=IdentidadDuplicada) as activar:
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
        self.datos['alta_google'] = self.client.session['google_alta']['flujo']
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

    def test_mensaje_suspendida_arriba_y_sin_alta(self):
        self.empresa.estado = 'suspendida'
        self.empresa.save()
        response = self.client.get(self.callback().url, secure=True)
        self.assertContains(response, 'Contacta a soporte')
        self.assertLess(response.content.index(b'Contacta a soporte'), response.content.index(b'id="login-id"'))
        self.assertNotIn('google_alta', self.client.session)
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_login_y_registro_muestran_google(self):
        login = self.client.get(reverse('accounts:login'), secure=True).content
        self.assertLess(login.index(b'Ingresar <'), login.index(b'Continuar con Google'))
        self.assertContains(self.client.get(self.url, secure=True), 'Continuar con Google')

    def test_no_intercambia_formularios_entre_cuentas(self):
        self.callback('eva@gmail.com')
        self.datos['alta_google'] = self.client.session['google_alta']['flujo']
        self.callback('libre@gmail.com')
        self.assertEqual(self.client.post(self.url, self.datos, secure=True).url, reverse('accounts:login'))
        self.assertFalse(Empresa.objects.filter(nit='9002').exists())

    def test_intercambio_oidc_firmado(self):
        """Solo se simulan los endpoints HTTP, Authlib valida el token y la sesión."""
        import json
        from time import time
        from joserfc import jwt
        from joserfc.jwk import RSAKey
        from requests import Response

        key = RSAKey.generate_key(2048, parameters={'kid': 'local'})
        issuer = 'https://accounts.google.com'
        metadata = {
            'issuer': issuer, 'authorization_endpoint': issuer + '/o/oauth2/v2/auth',
            'token_endpoint': 'https://oauth2.googleapis.com/token',
            'jwks_uri': 'https://www.googleapis.com/oauth2/v3/certs',
            'id_token_signing_alg_values_supported': ['RS256'],
        }

        def responder(method, url, **kwargs):
            if url == issuer + '/.well-known/openid-configuration':
                data = metadata
            elif url == metadata['jwks_uri']:
                data = {'keys': [key.as_dict(private=False)]}
            elif url == metadata['token_endpoint']:
                now = int(time())
                claims = dict(iss=issuer, aud='test', sub='123', email='ana@gmail.com',
                              email_verified=True, nonce=params['nonce'][0], exp=now + 600, iat=now)
                data = {'access_token': 'local', 'token_type': 'Bearer',
                        'id_token': jwt.encode({'alg': 'RS256', 'kid': 'local'}, claims, key)}
            else:
                self.fail('Solicitud HTTP inesperada')
            response = Response()
            response.status_code = 200
            response._content = json.dumps(data).encode()
            response.headers['Content-Type'] = 'application/json'
            return response

        with patch('requests.sessions.Session.request', side_effect=responder):
            inicio = self.client.post(reverse('accounts:google_inicio'), secure=True)
            params = parse_qs(urlsplit(inicio.url).query)
            self.client.get(reverse('accounts:google_callback'),
                            {'state': params['state'][0], 'code': 'test'}, secure=True)
            self.assertEqual(self.client.session['empresa_activa_id'], self.empresa.pk)

    def test_log_de_dominio_no_expone_codigo(self):
        with self.assertLogs('accounts.google_auth', level='WARNING') as log:
            self.client.get(reverse('accounts:google_callback'), {'code': 'no-publicar'})
        self.assertIn('uri_distinta', log.output[0])
        self.assertNotIn('no-publicar', log.output[0])

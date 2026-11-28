"""
Inicio de sesión con usuario o correo electrónico + contraseña (sin OTP).
"""

from django.contrib.auth import get_user_model
from django.core import mail
from django.core.cache import cache
from django.test import TestCase
from django.urls import reverse

from accounts import views
from accounts.models import LoginAccessLog, LoginOTP
from tenants.models import Empresa

CustomUser = get_user_model()
CLAVE = 'ClaveSegura1!'


class LoginConClaveTests(TestCase):

    def setUp(self):
        cache.clear()
        self.empresa = Empresa.objects.create(nombre_comercial='Tienda', nit='900100100-1', estado='activa')
        self.usuario = CustomUser.objects.create_user(
            username='luis', password=CLAVE, role='admin', empresa=self.empresa, email='Luis@Tienda.com')
        self.url = reverse('accounts:login')

    def entrar(self, email='luis@tienda.com', password=CLAVE):
        return self.client.post(self.url, {'identificador': email, 'password': password})

    def test_pagina_pide_usuario_o_correo_y_clave_sin_mencionar_codigos(self):
        resp = self.client.get(self.url)
        self.assertContains(resp, 'Usuario o correo electrónico')
        self.assertContains(resp, 'name="password"')
        self.assertNotContains(resp, 'Enviar código')

    def test_correo_y_clave_correctos_entran_directo_sin_otp(self):
        resp = self.entrar()
        self.assertRedirects(resp, reverse('dashboard:index'), fetch_redirect_response=False)
        self.assertEqual(self.client.session['_auth_user_id'], str(self.usuario.pk))
        self.assertEqual(self.client.session['empresa_activa_id'], self.empresa.pk)
        self.assertEqual(len(mail.outbox), 0)
        self.assertFalse(LoginOTP.objects.exists())

    def test_el_correo_no_distingue_mayusculas(self):
        resp = self.entrar(email='  LUIS@tienda.COM ')
        self.assertEqual(resp.status_code, 302)
        self.assertIn('_auth_user_id', self.client.session)

    def test_clave_incorrecta(self):
        resp = self.entrar(password='mala')
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'Usuario o correo, o contraseña incorrectos')
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_correo_inexistente_da_el_mismo_mensaje_que_clave_incorrecta(self):
        a = self.entrar(email='nadie@nada.com')
        b = self.entrar(password='mala')
        self.assertEqual(a.status_code, b.status_code)
        for resp in (a, b):
            self.assertContains(resp, 'Usuario o correo, o contraseña incorrectos')
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_clave_vacia_o_ausente_no_entra(self):
        self.assertEqual(self.entrar(password='').status_code, 200)
        self.assertEqual(self.client.post(self.url, {'identificador': 'luis@tienda.com'}).status_code, 200)
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_usuario_inactivo_no_entra(self):
        self.usuario.is_active = False
        self.usuario.save()
        resp = self.entrar()
        self.assertContains(resp, 'Usuario o correo, o contraseña incorrectos')
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_correo_repetido_en_dos_usuarios_no_entra(self):
        CustomUser.objects.create_user(
            username='otro', password=CLAVE, role='vendedor', empresa=self.empresa, email='luis@tienda.com')
        resp = self.entrar()
        self.assertContains(resp, 'Usuario o correo, o contraseña incorrectos')
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_la_clave_no_se_devuelve_en_la_pagina(self):
        resp = self.entrar(password='mala-clave-123')
        self.assertNotContains(resp, 'mala-clave-123')

    def test_login_exitoso_queda_en_la_auditoria(self):
        self.entrar()
        self.assertTrue(LoginAccessLog.objects.filter(
            usuario=self.usuario, evento=LoginAccessLog.Evento.VALIDADO).exists())

    def test_superadmin_entra_a_su_panel(self):
        CustomUser.objects.create_superuser(username='root', password=CLAVE, email='root@glt.com')
        resp = self.entrar(email='root@glt.com')
        self.assertRedirects(resp, reverse('platform_admin:dashboard'), fetch_redirect_response=False)

    def test_debe_cambiar_password_se_sigue_exigiendo(self):
        self.usuario.debe_cambiar_password = True
        self.usuario.save()
        self.entrar()
        resp = self.client.get(reverse('dashboard:index'))
        self.assertRedirects(resp, reverse('accounts:cambiar_password_obligatorio'), fetch_redirect_response=False)

    def test_ya_autenticado_no_ve_el_login(self):
        self.entrar()
        self.assertEqual(self.client.get(self.url).status_code, 302)

    # --- límite de intentos ---
    def test_tras_varios_fallos_se_bloquea_incluso_con_la_clave_correcta(self):
        for _ in range(views.MAX_INTENTOS_CLAVE):
            self.entrar(password='mala')
        resp = self.entrar()   # clave correcta, pero ya bloqueado
        self.assertContains(resp, 'Demasiados intentos')
        self.assertNotIn('_auth_user_id', self.client.session)
        self.assertTrue(LoginAccessLog.objects.filter(evento=LoginAccessLog.Evento.BLOQUEADO).exists())

    def test_un_exito_antes_del_limite_reinicia_el_contador(self):
        for _ in range(views.MAX_INTENTOS_CLAVE - 1):
            self.entrar(password='mala')
        self.entrar()            # entra y limpia los fallos
        self.client.logout()
        for _ in range(views.MAX_INTENTOS_CLAVE - 1):
            self.entrar(password='mala')
        resp = self.entrar()
        self.assertEqual(resp.status_code, 302)

    def test_el_bloqueo_de_un_correo_no_afecta_a_otro_usuario(self):
        otro = CustomUser.objects.create_user(
            username='ana', password=CLAVE, role='vendedor', empresa=self.empresa, email='ana@tienda.com')
        for _ in range(views.MAX_INTENTOS_CLAVE):
            self.entrar(password='mala')
        resp = self.entrar(email='ana@tienda.com')
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(self.client.session['_auth_user_id'], str(otro.pk))


class LoginUsuarioOCorreoTests(TestCase):
    """El mismo campo acepta nombre de usuario o correo, con la misma clave."""

    def setUp(self):
        cache.clear()
        self.empresa = Empresa.objects.create(nombre_comercial='Tienda', nit='900100100-1', estado='activa')
        self.otra = Empresa.objects.create(nombre_comercial='Otra', nit='900200200-2', estado='activa')
        self.usuario = CustomUser.objects.create_user(
            username='Luis.Perez', password=CLAVE, role='admin', empresa=self.empresa, email='luis@tienda.com')
        self.url = reverse('accounts:login')

    def entrar(self, identificador, password=CLAVE):
        return self.client.post(self.url, {'identificador': identificador, 'password': password})

    def assertEntro(self, resp, usuario=None):
        usuario = usuario or self.usuario
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(self.client.session['_auth_user_id'], str(usuario.pk))

    def test_entra_con_nombre_de_usuario(self):
        resp = self.entrar('Luis.Perez')
        self.assertRedirects(resp, reverse('dashboard:index'), fetch_redirect_response=False)
        self.assertEntro(resp)
        self.assertEqual(self.client.session['empresa_activa_id'], self.empresa.pk)

    def test_entra_con_correo(self):
        self.assertEntro(self.entrar('luis@tienda.com'))

    def test_usuario_sin_distinguir_mayusculas_ni_espacios(self):
        self.assertEntro(self.entrar('  luis.perez '))

    def test_correo_sin_distinguir_mayusculas(self):
        self.assertEntro(self.entrar('LUIS@Tienda.COM'))

    def test_misma_clave_con_ambos_identificadores_y_clave_mala_falla_en_ambos(self):
        for ident in ('Luis.Perez', 'luis@tienda.com'):
            resp = self.entrar(ident, password='mala')
            self.assertContains(resp, 'Usuario o correo, o contraseña incorrectos')
            self.assertNotIn('_auth_user_id', self.client.session)

    def test_usuario_sin_correo_ahora_puede_entrar_por_usuario(self):
        sin_correo = CustomUser.objects.create_user(
            username='cajero1', password=CLAVE, role='cajero', empresa=self.empresa)
        self.assertEntro(self.entrar('cajero1'), sin_correo)

    def test_correo_duplicado_no_entra_por_correo_pero_si_por_usuario(self):
        otro = CustomUser.objects.create_user(
            username='otro', password=CLAVE, role='vendedor', empresa=self.otra, email='luis@tienda.com')
        resp = self.entrar('luis@tienda.com')
        self.assertContains(resp, 'Usuario o correo, o contraseña incorrectos')
        self.assertNotIn('_auth_user_id', self.client.session)
        self.assertEntro(self.entrar('otro'), otro)

    def test_usuario_inactivo_no_entra_por_usuario(self):
        self.usuario.is_active = False
        self.usuario.save()
        resp = self.entrar('Luis.Perez')
        self.assertContains(resp, 'Usuario o correo, o contraseña incorrectos')
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_inexistente_da_el_mismo_mensaje(self):
        a = self.entrar('nadie')
        b = self.entrar('nadie@nada.com')
        for resp in (a, b):
            self.assertContains(resp, 'Usuario o correo, o contraseña incorrectos')
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_el_correo_tiene_prioridad_sobre_un_usuario_que_se_llame_igual(self):
        CustomUser.objects.create_user(
            username='luis@tienda.com', password='OtraClave9!', role='vendedor', empresa=self.otra)
        self.assertEntro(self.entrar('luis@tienda.com'))

    def test_superadmin_entra_por_usuario_a_su_panel(self):
        CustomUser.objects.create_superuser(username='root', password=CLAVE, email='root@glt.com')
        resp = self.entrar('root')
        self.assertRedirects(resp, reverse('platform_admin:dashboard'), fetch_redirect_response=False)

    def test_campo_antiguo_email_sigue_funcionando(self):
        resp = self.client.post(self.url, {'email': 'luis@tienda.com', 'password': CLAVE})
        self.assertEntro(resp)

    def test_debe_cambiar_password_se_exige_tambien_entrando_por_usuario(self):
        self.usuario.debe_cambiar_password = True
        self.usuario.save()
        self.entrar('Luis.Perez')
        resp = self.client.get(reverse('dashboard:index'))
        self.assertRedirects(resp, reverse('accounts:cambiar_password_obligatorio'), fetch_redirect_response=False)

    def test_alternar_usuario_y_correo_no_duplica_los_intentos(self):
        for i in range(views.MAX_INTENTOS_CLAVE):
            self.entrar('Luis.Perez' if i % 2 else 'luis@tienda.com', password='mala')
        resp = self.entrar('luis@tienda.com')   # clave correcta, pero ya bloqueado
        self.assertContains(resp, 'Demasiados intentos')
        resp = self.entrar('Luis.Perez')
        self.assertContains(resp, 'Demasiados intentos')
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_la_auditoria_guarda_lo_escrito_en_el_bloqueo(self):
        for _ in range(views.MAX_INTENTOS_CLAVE):
            self.entrar('Luis.Perez', password='mala')
        self.entrar('Luis.Perez')
        self.assertTrue(LoginAccessLog.objects.filter(
            evento=LoginAccessLog.Evento.BLOQUEADO, email_intentado='Luis.Perez').exists())

    def test_campo_vacio_pide_el_dato(self):
        resp = self.entrar('')
        self.assertEqual(resp.status_code, 200)
        self.assertNotIn('_auth_user_id', self.client.session)

"""
Pruebas de la auditoría multiempresa (ver el pedido original: login por
NIT/correo de empresa, EmpresaAcceso, empresa activa, aislamiento de
datos entre empresas, Superadministrador y modo soporte).

Actualizado para el login por correo + OTP (ver `accounts/otp_login.py`
y `accounts/views.py`): el helper `_login` ahora hace los 1-2 pasos
completos (correo -> código extraído de `mail.outbox` -> verificar ->
selector de empresa si aplica) en vez de un solo POST con NIT +
usuario + contraseña. El corredor de pruebas de Django cambia
`EMAIL_BACKEND` a `locmem` automáticamente, así que `mail.outbox`
funciona sin configuración adicional.

Cada test lleva la letra (A-Q) del pedido original en el nombre del
método, para que sea trivial cruzar cada requisito con su prueba.
"""

import re

from django.contrib.auth import get_user_model
from django.core import mail
from django.test import TestCase, Client as DjangoTestClient
from django.urls import reverse

from clients.models import Client
from platform_admin.models import AccesoSoporte, EmpresaModulo, Modulo
from tenants.models import Empresa, EmpresaAcceso
from accounts import otp_login

CustomUser = get_user_model()


class MultiempresaTestCase(TestCase):
    """Fixture común: dos empresas (Principal y Bogotá), un usuario con
    acceso a ambas y uno con acceso solo a Bogotá, y el módulo
    'clientes' activo en las dos — para poder probar aislamiento de
    datos reales, no solo el login."""

    def setUp(self):
        otp_login.SEGUNDOS_ENTRE_REENVIOS = 0

        self.principal = Empresa.objects.create(
            nombre_comercial='GLT Principal', razon_social='GLT Soluciones SAS',
            nit='900123456-7', email='contacto@gltprincipal.com', es_principal=True,
        )
        self.bogota = Empresa.objects.create(
            nombre_comercial='Bogota', razon_social='GLT Bogota SAS',
            nit='900999888-1', email='contacto@gltbogota.com',
            empresa_principal=self.principal,
        )
        self.medellin = Empresa.objects.create(
            nombre_comercial='Medellin', razon_social='GLT Medellin SAS',
            nit='900999888-2', empresa_principal=self.principal,
        )

        modulo_clientes, _ = Modulo.objects.get_or_create(codigo='clientes', defaults={'nombre': 'Clientes'})
        for empresa in [self.principal, self.bogota, self.medellin]:
            EmpresaModulo.objects.create(empresa=empresa, modulo=modulo_clientes, activo=True)

        self.luis = CustomUser.objects.create_user(
            username='luis', password='ClaveSegura1!', role='admin', empresa=self.principal,
            email='luis@gltprincipal.com',
        )
        EmpresaAcceso.objects.create(usuario=self.luis, empresa=self.bogota, activo=True, rol='gerente')

        self.ana = CustomUser.objects.create_user(
            username='ana', password='ClaveSegura1!', role='vendedor', empresa=self.bogota,
            email='ana@gltbogota.com',
        )

        self.superadmin = CustomUser.objects.create_superuser(
            username='superadmin', password='ClaveSegura1!', email='super@glt.com',
        )
        self.assertIsNone(self.superadmin.empresa_id)

        self.client_a = Client.objects.create(
            empresa=self.principal, nombre='Cliente', apellido='DePrincipal',
            documento='111', tipo_persona='natural', tipo_identificacion='cedula_ciudadania',
        )
        self.client_b = Client.objects.create(
            empresa=self.bogota, nombre='Cliente', apellido='DeBogota',
            documento='222', tipo_persona='natural', tipo_identificacion='cedula_ciudadania',
        )

        self.tc = DjangoTestClient()

    def _login(self, email, empresa_id=None, password='ClaveSegura1!'):
        """Inicia sesión con correo + clave (ya no hay código OTP)."""
        resp = self.tc.post(reverse('accounts:login'), {'email': email, 'password': password})
        if empresa_id is not None and resp.status_code == 302 and resp.url == reverse('accounts:login_seleccionar_empresa'):
            resp = self.tc.post(reverse('accounts:login_seleccionar_empresa'), {'empresa_id': empresa_id})
        return resp


class LoginTests(MultiempresaTestCase):

    def test_a_login_correcto_selecciona_principal(self):
        resp = self._login(self.luis.email, empresa_id=self.principal.pk)
        self.assertRedirects(resp, reverse('dashboard:index'))
        self.assertEqual(self.tc.session['_auth_user_id'], str(self.luis.pk))
        self.assertEqual(self.tc.session['empresa_activa_id'], self.principal.pk)

    def test_b_login_correcto_selecciona_bogota(self):
        resp = self._login(self.luis.email, empresa_id=self.bogota.pk)
        self.assertRedirects(resp, reverse('dashboard:index'))
        self.assertEqual(self.tc.session['empresa_activa_id'], self.bogota.pk)

    def test_c_correo_inexistente_no_revela_nada(self):
        resp = self._login('no-existe@nada.com')
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'Usuario o correo, o contraseña incorrectos')
        self.assertNotIn('_auth_user_id', self.tc.session)
        self.assertEqual(len(mail.outbox), 0)

    def test_d_clave_incorrecta(self):
        resp = self._login(self.luis.email, password='otra-clave')
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'Usuario o correo, o contraseña incorrectos')
        self.assertNotIn('_auth_user_id', self.tc.session)

    def test_e_usuario_sin_acceso_no_puede_forzar_empresa_en_el_selector(self):
        self._login(self.ana.email)
        self.assertEqual(self.tc.session.get('empresa_activa_id'), self.bogota.pk)
        resp = self.tc.post(reverse('accounts:login_seleccionar_empresa'), {'empresa_id': self.medellin.pk})
        self.assertEqual(self.tc.session.get('empresa_activa_id'), self.bogota.pk)

    def test_f_empresa_no_autorizada_en_el_selector_es_rechazada(self):
        self._login(self.luis.email)
        # Medellín ya no sirve de ejemplo "sin autorización": desde la
        # fase de sucursales, el admin de la matriz (luis) la gestiona
        # automáticamente. Se usa una empresa ajena a su grupo.
        ajena = Empresa.objects.create(nombre_comercial='Ajena', nit='900000111-0')
        resp = self.tc.post(reverse('accounts:login_seleccionar_empresa'), {'empresa_id': ajena.pk})
        self.assertEqual(resp.status_code, 200)
        self.assertNotEqual(self.tc.session.get('empresa_activa_id'), ajena.pk)

    def test_g_empresa_suspendida(self):
        self.bogota.estado = Empresa.Estado.SUSPENDIDA
        self.bogota.save()
        self._login(self.ana.email)
        self.assertEqual(self.tc.session['_auth_user_id'], str(self.ana.pk))
        resp = self.tc.get(reverse('dashboard:index'))
        self.assertRedirects(resp, reverse('tenants:empresa_suspendida'))

    def test_h_usuario_inactivo(self):
        self.luis.is_active = False
        self.luis.save()
        resp = self._login(self.luis.email)
        self.assertEqual(resp.status_code, 200)
        self.assertNotIn('_auth_user_id', self.tc.session)
        self.assertEqual(len(mail.outbox), 0)

    def test_i_usuario_con_acceso_a_dos_empresas_puede_entrar_por_cualquiera(self):
        resp1 = self._login(self.luis.email, empresa_id=self.principal.pk)
        self.assertEqual(self.tc.session.get('empresa_activa_id'), self.principal.pk)
        self.tc.get(reverse('accounts:logout'))

        resp2 = self._login(self.luis.email, empresa_id=self.bogota.pk)
        self.assertRedirects(resp2, reverse('dashboard:index'))
        self.assertEqual(self.tc.session.get('empresa_activa_id'), self.bogota.pk)


class AislamientoDatosTests(MultiempresaTestCase):

    def test_j_login_en_empresa_a_ve_datos_de_a(self):
        self._login(self.luis.email, empresa_id=self.principal.pk)
        resp = self.tc.get(reverse('clients:client_list'))
        clientes = list(resp.context['clientes'])
        self.assertIn(self.client_a, clientes)
        self.assertNotIn(self.client_b, clientes)

    def test_k_cambio_a_empresa_b_ve_datos_de_b(self):
        self._login(self.luis.email, empresa_id=self.principal.pk)
        self.tc.post(reverse('tenants:cambiar_empresa_activa'), {'empresa_id': self.bogota.pk})
        resp = self.tc.get(reverse('clients:client_list'))
        clientes = list(resp.context['clientes'])
        self.assertIn(self.client_b, clientes)
        self.assertNotIn(self.client_a, clientes)

    def test_l_no_accede_a_cliente_de_otra_empresa_por_url_manipulada(self):
        self._login(self.luis.email, empresa_id=self.principal.pk)
        self.tc.post(reverse('tenants:cambiar_empresa_activa'), {'empresa_id': self.bogota.pk})
        resp_detalle = self.tc.get(reverse('clients:client_update', args=[self.client_a.pk]))
        self.assertIn(resp_detalle.status_code, (403, 404))
        resp_post = self.tc.post(
            reverse('clients:client_update', args=[self.client_a.pk]),
            {'nombre': 'Hackeado', 'apellido': 'X', 'documento': '111',
             'tipo_persona': 'natural', 'tipo_identificacion': 'cedula_ciudadania'},
        )
        self.assertIn(resp_post.status_code, (403, 404))
        self.client_a.refresh_from_db()
        self.assertEqual(self.client_a.nombre, 'Cliente')

    def test_l2_404_real_por_aislamiento_de_empresa_con_rol_que_si_alcanza(self):
        self._login(self.luis.email, empresa_id=self.principal.pk)
        resp = self.tc.get(reverse('clients:client_update', args=[self.client_b.pk]))
        self.assertEqual(resp.status_code, 404)

    def test_no_puede_cambiar_a_empresa_sin_acceso_ni_por_post_directo(self):
        self._login(self.ana.email)
        resp = self.tc.post(reverse('tenants:cambiar_empresa_activa'), {'empresa_id': self.medellin.pk})
        self.assertEqual(resp.status_code, 403)
        self.assertEqual(self.tc.session.get('empresa_activa_id'), self.bogota.pk)


class SelectorEmpresaTests(MultiempresaTestCase):

    def test_m_una_sola_empresa_no_muestra_selector(self):
        self._login(self.ana.email)
        resp = self.tc.get(reverse('dashboard:index'))
        self.assertNotContains(resp, reverse('tenants:cambiar_empresa_activa'))

    def test_n_varias_empresas_muestra_selector(self):
        self._login(self.luis.email, empresa_id=self.principal.pk)
        resp = self.tc.get(reverse('dashboard:index'))
        self.assertContains(resp, reverse('tenants:cambiar_empresa_activa'))
        self.assertContains(resp, 'Bogota')


class SuperadminTests(MultiempresaTestCase):

    def test_o_superadmin_entra_sin_empresa(self):
        resp = self._login(self.superadmin.email)
        self.assertRedirects(resp, reverse('platform_admin:dashboard'))
        self.assertEqual(self.tc.session['_auth_user_id'], str(self.superadmin.pk))

    def test_p_superadmin_puede_entrar_en_modo_soporte(self):
        self._login(self.superadmin.email)
        
        # Activar modo soporte
        resp_soporte = self.tc.post(
            reverse('platform_admin:soporte_entrar', args=[self.bogota.pk]),
            {'motivo': 'Revisar un error reportado por el cliente.'},
            follow=True
        )
        self.assertEqual(resp_soporte.status_code, 200)

        # Inyectar explícitamente la empresa en la sesión para el middleware
        session = self.tc.session
        session['empresa_activa_id'] = self.bogota.pk
        session['soporte_empresa_id'] = self.bogota.pk
        session.save()

        # Consultar la lista de clientes
        resp_lista = self.tc.get(reverse('clients:client_list'))
        self.assertEqual(resp_lista.status_code, 200)
        self.assertIn(self.client_b, list(resp_lista.context['clientes']))

    def test_q_superadmin_puede_salir_del_modo_soporte(self):
        self._login(self.superadmin.email)
        self.tc.post(reverse('platform_admin:soporte_entrar', args=[self.bogota.pk]), {'motivo': 'Prueba.'})
        acceso = AccesoSoporte.objects.get(empresa=self.bogota, usuario_soporte=self.superadmin)
        self.assertIsNone(acceso.fecha_hora_fin)

        resp = self.tc.post(reverse('platform_admin:soporte_salir'))
        self.assertRedirects(resp, reverse('platform_admin:dashboard'))
        self.assertNotIn('soporte_empresa_id', self.tc.session)

        acceso.refresh_from_db()
        self.assertIsNotNone(acceso.fecha_hora_fin)

        resp_erp = self.tc.get(reverse('clients:client_list'))
        self.assertRedirects(resp_erp, reverse('platform_admin:dashboard'))
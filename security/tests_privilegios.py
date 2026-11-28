"""Roles y privilegios: Dueño, defaults, restricción y concesión por URL."""

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from platform_admin.models import EmpresaModulo, Modulo
from security.models import PrivilegioRol
from security.privilegios import PERMISOS, URL_A_PERMISO, permisos_del_rol, valor_por_defecto
from tenants.models import Empresa

User = get_user_model()


class PrivilegiosBase(TestCase):
    def setUp(self):
        self.empresa = Empresa.objects.create(nombre_comercial='Tienda', nit='900500000-1', estado='activa')
        for codigo in ('clientes', 'ventas', 'inventario', 'reportes', 'caja', 'compras', 'proveedores'):
            modulo, _ = Modulo.objects.get_or_create(codigo=codigo, defaults={'nombre': codigo.title()})
            EmpresaModulo.objects.update_or_create(empresa=self.empresa, modulo=modulo, defaults={'activo': True})
        mk = lambda u, rol, **kw: User.objects.create_user(
            username=u, password='x', role=rol, empresa=self.empresa, email=f'{u}@x.com', **kw)
        self.dueno = mk('dueno', 'admin', es_dueno=True)
        self.admin = mk('admin', 'admin')
        self.vendedor = mk('vendedor', 'vendedor')
        self.cajero = mk('cajero', 'cajero')

    def entrar(self, usuario):
        self.client.force_login(usuario)


class CatalogoTests(TestCase):
    def test_todas_las_urls_del_catalogo_existen(self):
        from django.urls import NoReverseMatch, get_resolver
        nombres = set()

        def recorrer(resolver, ns=''):
            for p in resolver.url_patterns:
                if hasattr(p, 'url_patterns'):
                    recorrer(p, f'{ns}{p.namespace}:' if p.namespace else ns)
                elif p.name:
                    nombres.add(f'{ns}{p.name}')
        recorrer(get_resolver())
        faltan = sorted(u for u in URL_A_PERMISO if u not in nombres)
        self.assertEqual(faltan, [])

    def test_defaults_replican_reglas_actuales(self):
        self.assertTrue(valor_por_defecto('admin', 'configuracion.empresa'))
        self.assertTrue(valor_por_defecto('vendedor', 'ventas.crear'))
        self.assertFalse(valor_por_defecto('cajero', 'ventas.crear'))
        self.assertTrue(valor_por_defecto('cajero', 'caja.cerrar'))
        self.assertFalse(valor_por_defecto('vendedor', 'usuarios.ver'))


class MatrizTests(PrivilegiosBase):
    def test_defaults_y_overrides(self):
        self.assertIn('ventas.crear', permisos_del_rol(self.empresa, 'vendedor'))
        PrivilegioRol.objects.create(empresa=self.empresa, rol='vendedor', codigo='ventas.crear', permitido=False)
        PrivilegioRol.objects.create(empresa=self.empresa, rol='cajero', codigo='ventas.crear', permitido=True)
        self.assertNotIn('ventas.crear', permisos_del_rol(self.empresa, 'vendedor'))
        self.assertIn('ventas.crear', permisos_del_rol(self.empresa, 'cajero'))

    def test_override_no_se_filtra_a_otra_empresa(self):
        otra = Empresa.objects.create(nombre_comercial='Otra', nit='900500001-1', estado='activa')
        PrivilegioRol.objects.create(empresa=otra, rol='vendedor', codigo='ventas.crear', permitido=False)
        self.assertIn('ventas.crear', permisos_del_rol(self.empresa, 'vendedor'))


class EnforcementTests(PrivilegiosBase):
    def test_vendedor_por_defecto_accede_a_clientes_y_ventas(self):
        self.entrar(self.vendedor)
        self.assertEqual(self.client.get(reverse('clients:client_list')).status_code, 200)
        self.assertEqual(self.client.get(reverse('sales:sale_list')).status_code, 200)

    def test_quitar_privilegio_bloquea_la_url(self):
        PrivilegioRol.objects.create(empresa=self.empresa, rol='vendedor', codigo='clientes.ver', permitido=False)
        self.entrar(self.vendedor)
        self.assertEqual(self.client.get(reverse('clients:client_list')).status_code, 403)

    def test_administrador_tambien_es_restringible(self):
        PrivilegioRol.objects.create(empresa=self.empresa, rol='admin', codigo='clientes.ver', permitido=False)
        self.entrar(self.admin)
        self.assertEqual(self.client.get(reverse('clients:client_list')).status_code, 403)

    def test_dueno_no_es_restringible(self):
        PrivilegioRol.objects.create(empresa=self.empresa, rol='admin', codigo='clientes.ver', permitido=False)
        self.entrar(self.dueno)
        self.assertEqual(self.client.get(reverse('clients:client_list')).status_code, 200)

    def test_conceder_privilegio_supera_la_regla_antigua(self):
        # Cajero no tiene 'proveedores.ver' ni pasa role_required(ROLES_COMPRAS)...
        self.entrar(self.cajero)
        self.assertEqual(self.client.get(reverse('providers:provider_list')).status_code, 403)
        # ...hasta que el Dueño se lo concede.
        PrivilegioRol.objects.create(empresa=self.empresa, rol='cajero', codigo='proveedores.ver', permitido=True)
        self.assertEqual(self.client.get(reverse('providers:provider_list')).status_code, 200)

    def test_vendedor_sin_privilegio_de_usuarios(self):
        self.entrar(self.vendedor)
        self.assertEqual(self.client.get(reverse('accounts:user_list')).status_code, 403)


class PantallaRolesTests(PrivilegiosBase):
    def test_solo_el_dueno_entra(self):
        for usuario in (self.admin, self.vendedor):
            self.entrar(usuario)
            self.assertEqual(self.client.get(reverse('security:roles')).status_code, 403)
        self.entrar(self.dueno)
        self.assertEqual(self.client.get(reverse('security:roles')).status_code, 200)

    def test_admin_no_puede_guardar(self):
        self.entrar(self.admin)
        r = self.client.post(reverse('security:roles'), {'rol': 'vendedor', 'permisos': []})
        self.assertEqual(r.status_code, 403)
        self.assertFalse(PrivilegioRol.objects.exists())

    def test_dueno_guarda_solo_diferencias(self):
        self.entrar(self.dueno)
        defaults = {c for c in PERMISOS if valor_por_defecto('vendedor', c)}
        marcados = (defaults - {'ventas.anular'}) | {'reportes.ventas'}
        r = self.client.post(reverse('security:roles'), {'rol': 'vendedor', 'permisos': sorted(marcados)})
        self.assertEqual(r.status_code, 302)
        filas = {(f.codigo, f.permitido) for f in PrivilegioRol.objects.filter(empresa=self.empresa, rol='vendedor')}
        self.assertEqual(filas, {('ventas.anular', False), ('reportes.ventas', True)})

    def test_restablecer_borra_cambios(self):
        PrivilegioRol.objects.create(empresa=self.empresa, rol='vendedor', codigo='ventas.crear', permitido=False)
        self.entrar(self.dueno)
        self.client.post(reverse('security:roles'), {'rol': 'vendedor', 'restablecer': '1'})
        self.assertFalse(PrivilegioRol.objects.exists())

    def test_rol_dueno_no_se_edita(self):
        self.entrar(self.dueno)
        self.client.post(reverse('security:roles'), {'rol': 'dueno', 'permisos': []})
        self.assertFalse(PrivilegioRol.objects.exists())

    def test_sidebar_muestra_enlace_solo_al_dueno(self):
        self.entrar(self.dueno)
        self.assertContains(self.client.get(reverse('clients:client_list')), 'Roles y privilegios')
        self.entrar(self.admin)
        self.assertNotContains(self.client.get(reverse('clients:client_list')), 'Roles y privilegios')


class UsuariosDuenoTests(PrivilegiosBase):
    def test_admin_no_edita_al_dueno(self):
        self.entrar(self.admin)
        r = self.client.get(reverse('accounts:user_update', args=[self.dueno.pk]))
        self.assertEqual(r.status_code, 302)

    def test_campo_dueno_solo_para_el_dueno(self):
        self.entrar(self.admin)
        r = self.client.get(reverse('accounts:user_update', args=[self.vendedor.pk]))
        self.assertNotIn('es_dueno', r.context['form'].fields)
        self.entrar(self.dueno)
        r = self.client.get(reverse('accounts:user_update', args=[self.vendedor.pk]))
        self.assertIn('es_dueno', r.context['form'].fields)

    def test_no_se_puede_quitar_el_ultimo_dueno(self):
        self.entrar(self.dueno)
        datos = {'username': 'dueno', 'first_name': '', 'last_name': '', 'email': 'dueno@x.com',
                 'telefono': '', 'role': 'admin', 'is_active': 'on'}  # sin es_dueno
        self.client.post(reverse('accounts:user_update', args=[self.dueno.pk]), datos)
        self.dueno.refresh_from_db()
        self.assertTrue(self.dueno.es_dueno)

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from platform_admin.models import EmpresaModulo
from tenants.models import Empresa
from tenants.programas import Programa, destino_programa

from .models import PlatoMenu


class ProgramaRestauranteTests(TestCase):
    def test_alta_configuracion_y_pedido_del_mesero(self):
        usuarios = get_user_model()
        superadmin = usuarios.objects.create_superuser('plataforma', 'plataforma@example.com', 'Clave8459')
        self.client.force_login(superadmin)
        alta = reverse('platform_admin:alta_programa')
        datos = {
            'nit': '900555123', 'representante_legal': 'Ana Pérez',
            'admin_username': 'ana', 'admin_email': 'ana@example.com',
        }
        self.assertContains(self.client.post(alta, {**datos, 'programa': Programa.FARMACIA}), 'próxima fase')
        self.assertFalse(Empresa.objects.filter(nit=datos['nit']).exists())
        self.assertEqual(self.client.post(alta, {**datos, 'programa': Programa.GASTRONOMIA}).status_code, 302)
        empresa = Empresa.objects.get(nit=datos['nit'])
        self.assertEqual(destino_programa(empresa), 'gastronomia:inicio')
        self.assertSetEqual(
            set(EmpresaModulo.objects.filter(empresa=empresa).values_list('modulo__codigo', flat=True)),
            {'gastronomia', 'ventas', 'inventario', 'caja', 'clientes'},
        )
        duena = usuarios.objects.get(username='ana')
        duena.debe_cambiar_password = False
        duena.save(update_fields=['debe_cambiar_password'])
        self.client.force_login(duena)
        inicio = reverse('gastronomia:inicio')
        menu = reverse('gastronomia:menu')
        asistente = reverse('company:onboarding')
        self.assertRedirects(self.client.get(inicio), asistente)
        respuesta = self.client.post(asistente, {
            'accion': 'guardar', 'empresa': str(empresa.pk), 'nombre_comercial': 'La Esquina', 'razon_social': 'La Esquina SAS',
            'tipo_empresa': 'juridica', 'regimen_tributario': 'comun', 'telefono': '3105550101',
            'correo': 'ana@example.com', 'direccion': 'Calle 1', 'pais': 'Colombia',
            'departamento': 'Cundinamarca', 'municipio': 'Chía', 'moneda': 'COP', 'nit_confirmado': 'on',
        })
        self.assertRedirects(respuesta, asistente + '?paso=identidad')
        self.assertContains(self.client.get(inicio), 'Configura tu restaurante')
        self.assertRedirects(self.client.post(inicio, {'nombre_comercial': 'La Esquina'}), menu)
        self.assertRedirects(self.client.post(menu, {
            'nombre': 'Arepa', 'categoria': 'Platos', 'precio': '10000', 'visible': 'on',
        }), menu)
        plato = PlatoMenu.objects.get()
        receta = reverse('gastronomia:receta_version', args=[plato.producto_empresa_id])
        self.assertContains(self.client.get(menu), receta)

        mesero = usuarios.objects.create_user('mesero', role='vendedor', empresa=empresa)
        self.client.force_login(mesero)
        pedido = reverse('gastronomia:pedido')
        self.assertRedirects(self.client.get(inicio), pedido)
        self.assertContains(self.client.get(pedido), 'Arepa')
        self.assertRedirects(self.client.post(pedido, {'accion': 'agregar', 'plato': plato.pk}), pedido)
        linea = self.client.get(pedido).context['detalle'][0]['id']
        self.assertRedirects(self.client.post(pedido, {
            'accion': 'guardar', 'linea': linea, 'cantidad': 2, 'indicaciones': 'Sin cebolla',
        }), pedido)
        respuesta = self.client.get(pedido)
        self.assertContains(respuesta, 'Sin cebolla')
        self.assertEqual(respuesta.context['total'], 20000)
        self.assertRedirects(self.client.post(pedido, {'accion': 'quitar', 'linea': linea}), pedido)
        self.assertFalse(self.client.get(pedido).context['detalle'])
        self.assertNotEqual(self.client.get(menu).status_code, 200)


    def test_asignar_programa_conserva_datos_y_modulos_existentes(self):
        from platform_admin.models import Modulo, RegistroAuditoria

        usuarios = get_user_model()
        superadmin = usuarios.objects.create_superuser('plataforma', 'plataforma@example.com', 'Clave8459')
        empresa = Empresa.objects.create(nombre_comercial='El Taller', nit='900999123')
        propietario = usuarios.objects.create_user('dueno', empresa=empresa)
        modulo = Modulo.objects.create(codigo='extra-prueba', nombre='Módulo adicional')
        EmpresaModulo.objects.create(empresa=empresa, modulo=modulo)
        self.client.force_login(superadmin)
        url = reverse('platform_admin:asignar_programa', args=[empresa.pk])
        detalle = reverse('platform_admin:empresa_detail', args=[empresa.pk])
        self.assertContains(self.client.get(url), 'Tienda de ventas y servicios')
        for _ in range(2):
            self.assertRedirects(self.client.post(url, {'programa': Programa.SERVICIOS}), detalle,
                                 fetch_redirect_response=False)
        empresa.refresh_from_db()
        self.assertEqual(empresa.programa, Programa.SERVICIOS)
        self.assertEqual(empresa.nombre_comercial, 'El Taller')
        self.assertTrue(usuarios.objects.filter(pk=propietario.pk, empresa=empresa).exists())
        self.assertSetEqual(
            set(EmpresaModulo.objects.filter(empresa=empresa, activo=True).values_list('modulo__codigo', flat=True)),
            {'extra-prueba', 'ventas', 'caja', 'clientes', 'inventario', 'compras', 'reparaciones'},
        )
        self.assertEqual(RegistroAuditoria.objects.filter(
            empresa=empresa, accion='Asignó un programa a la empresa',
        ).count(), 1)

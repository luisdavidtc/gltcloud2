from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from datetime import timedelta

from clients.models import Client
from sales.models import Sale

from tenants.models import Empresa
from platform_admin.models import EmpresaModulo, Modulo


class DashboardUtilidadTests(TestCase):
    def test_solo_dueno_recibe_ganancia_y_serie_de_utilidad(self):
        empresa = Empresa.objects.create(nombre_comercial='Dashboard', nit='DASH-PRUEBA')
        modulo, _ = Modulo.objects.get_or_create(codigo='ventas', defaults={'nombre': 'Ventas'})
        EmpresaModulo.objects.create(empresa=empresa, modulo=modulo)
        usuario = get_user_model().objects.create_user(
            username='dashboard-admin', empresa=empresa, role='admin', es_dueno=True,
        )
        self.client.force_login(usuario)
        url = reverse('dashboard:index')
        respuesta = self.client.get(url, {'fragmento': '1'})
        self.assertContains(respuesta, 'Ganancia del mes')
        self.assertIn('utilidad', respuesta.context['grafico'])

        for rol in ('admin', 'vendedor'):
            with self.subTest(rol=rol):
                usuario.role = rol
                usuario.es_dueno = False
                usuario.save(update_fields=['role', 'es_dueno'])
                respuesta = self.client.get(url, {'fragmento': '1'})
                self.assertContains(respuesta, 'Ventas del día')
                self.assertNotContains(respuesta, 'Ganancia del mes')
                self.assertNotIn('utilidad', respuesta.context['grafico'])


class DashboardProgramasTests(TestCase):
    def empresa(self, programa, *modulos, matriz=None):
        empresa = Empresa.objects.create(nombre_comercial=programa, nit=f'PRUEBA-{Empresa.objects.count()}',
                                         programa=programa, empresa_principal=matriz)
        for codigo in modulos:
            modulo, _ = Modulo.objects.get_or_create(codigo=codigo, defaults={'nombre': codigo})
            EmpresaModulo.objects.create(empresa=empresa, modulo=modulo)
        return empresa

    def usuario(self, empresa, rol='admin'):
        return get_user_model().objects.create_user(
            f'{empresa.pk}-{rol}', empresa=empresa, role=rol, es_dueno=rol == 'admin',
        )

    def venta(self, empresa, vendedor, total, dias=0):
        cliente, _ = Client.objects.get_or_create(empresa=empresa, documento='20', defaults={'nombre': 'Consumo'})
        venta, = Sale.objects.bulk_create([
            Sale(empresa=empresa, cliente=cliente, vendedor=vendedor, total=total, estado=Sale.Estado.COMPLETADA),
        ])
        Sale.objects.filter(pk=venta.pk).update(fecha=timezone.now() - timedelta(days=dias))

    def panel(self, usuario, **params):
        self.client.force_login(usuario)
        return self.client.get(reverse('dashboard:index'), {'fragmento': 1, **params})

    def test_programas_y_modulo_inactivo(self):
        casos = (
            ('tienda_sencilla', ('caja',), 'Mi caja'),
            ('gastronomia', ('gastronomia', 'inventario'), 'Inventario bajo'),
            ('mayorista', ('creditos',), 'Cartera por cobrar'),
            ('ventas_servicios', ('reparaciones',), 'Equipos en reparación'),
        )
        for programa, modulos, esperado in casos:
            with self.subTest(programa=programa):
                empresa = self.empresa(programa, *modulos)
                usuario = self.usuario(empresa)
                respuesta = self.panel(usuario)
                self.assertContains(respuesta, esperado)
                for otro in {caso[2] for caso in casos} - {esperado}:
                    self.assertNotContains(respuesta, otro)
                EmpresaModulo.objects.filter(empresa=empresa).delete()
                self.assertNotContains(self.panel(usuario), esperado)

    def test_cajero_y_aislamiento_de_empresa_y_sucursal(self):
        empresa = self.empresa('tienda_sencilla', 'ventas', 'caja')
        sucursal = self.empresa('tienda_sencilla', 'ventas', matriz=empresa)
        otra = self.empresa('tienda_sencilla', 'ventas')
        dueno = self.usuario(empresa)
        cajero = self.usuario(empresa, 'cajero')
        self.venta(empresa, dueno, 5000)
        self.venta(empresa, cajero, 3000)
        self.venta(sucursal, self.usuario(sucursal), 71000)
        self.venta(otra, self.usuario(otra), 81000)
        respuesta = self.panel(cajero, empresa=sucursal.pk)
        self.assertEqual(respuesta.context['kpis'][0]['valor'], '$3.000')
        self.assertEqual(respuesta.context['grafico']['ventas'][-1], 3000)
        self.assertNotIn('utilidad', respuesta.context['grafico'])
        self.assertEqual(self.panel(dueno).context['kpis'][0]['valor'], '$8.000')

    def test_periodos_comparacion_y_carga_en_dos_etapas(self):
        empresa = self.empresa('tienda_sencilla', 'ventas')
        dueno = self.usuario(empresa)
        self.venta(empresa, dueno, 3000)
        self.venta(empresa, dueno, 2000, dias=1)
        semanas = self.panel(dueno, periodo='semana', grafico='30')
        self.assertEqual(semanas.context['kpis'][0]['cambio'], 50)
        self.assertEqual(semanas.context['kpis'][-1]['valor'], '$2.500')
        self.assertEqual(len(semanas.context['grafico']['labels']), 30)
        self.assertEqual(self.panel(dueno).context['kpis'][-1]['valor'], '$3.000')
        self.assertEqual(self.panel(dueno, periodo='mes').context['periodo'], 'mes')
        inicial = self.client.get(reverse('dashboard:index'))
        self.assertContains(inicial, 'data-cargar')
        self.assertNotContains(inicial, 'dash-chart-data')
        self.assertContains(inicial, 'aria-label="Solicitar ayuda"')

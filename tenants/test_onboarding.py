from types import SimpleNamespace

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from company.models import Company
from gastronomia.models import MesaSalon
from platform_admin.models import EmpresaModulo, Modulo, RegistroAuditoria

from .models import AsistenteEmpresa, Empresa
from .onboarding_pasos import pendientes
from .programas import Programa


class AsistenteTests(TestCase):
    def setUp(self):
        self.empresa = Empresa.objects.create(nombre_comercial='Nuevo negocio', nit='901234567-7', programa=Programa.TIENDA)
        self.estado = AsistenteEmpresa.objects.create(empresa=self.empresa)
        self.dueno = get_user_model().objects.create_user(
            'dueño', role='admin', empresa=self.empresa, es_dueno=True,
        )
        self.client.force_login(self.dueno)
        self.url = reverse('company:onboarding')
        self.datos = {
            'accion': 'guardar', 'empresa': str(self.empresa.pk), 'nombre_comercial': 'Nuevo', 'razon_social': 'Nuevo SAS',
            'tipo_empresa': 'juridica', 'regimen_tributario': 'comun', 'actividad_economica': 'Ventas',
            'telefono': '3105550101', 'correo': 'negocio@example.com', 'direccion': 'Calle 1',
            'pais': 'Colombia', 'departamento': 'Cundinamarca', 'municipio': 'Chía', 'moneda': 'COP',
            'nit_confirmado': 'on', 'nit': '123-0',
        }

    def confirmar_datos(self):
        Empresa.objects.filter(pk=self.empresa.pk).update(nit='901234567-7')
        from .onboarding_forms import DatosEmpresaForm
        campo = DatosEmpresaForm(nit_asignado='901234567', instance=Company.para_empresa(self.empresa))
        nit = f'901234567-{campo.dv}'
        Empresa.objects.filter(pk=self.empresa.pk).update(nit=nit)
        self.empresa.nit = nit
        self.assertRedirects(self.client.post(self.url, self.datos), self.url + '?paso=identidad')

    def test_requiere_datos_y_preserva_nit(self):
        from accounts.views import _destino_post_login

        self.assertEqual(_destino_post_login(self.dueno, object(), empresa=self.empresa), 'company:onboarding')
        self.assertRedirects(self.client.get(reverse('dashboard:index')), self.url)
        self.assertContains(self.client.get(self.url + '?paso=final'), 'Confirmo que el NIT')
        self.assertEqual(self.client.post(self.url, {'empresa': str(self.empresa.pk), 'accion': 'saltar'}).status_code, 403)
        Empresa.objects.filter(pk=self.empresa.pk).update(nit='invalido')
        self.assertContains(self.client.post(self.url, self.datos), 'El NIT asignado es inválido')
        self.confirmar_datos()
        self.empresa.refresh_from_db()
        self.assertNotEqual(self.empresa.nit, '123-0')
        self.assertEqual(self.empresa.ciudad, 'Chía')
        self.assertEqual(Company.objects.get(empresa=self.empresa).razon_social, 'Nuevo SAS')

    def test_opcionales_pendientes_y_cambio_de_programa(self):
        self.confirmar_datos()
        for clave in ('identidad', 'importar', 'saldos', 'factura', 'tienda', 'usuarios'):
            self.assertEqual(self.client.post(self.url + '?paso=' + clave, {'empresa': str(self.empresa.pk), 'accion': 'saltar'}).status_code, 302)
        self.client.logout()
        self.client.force_login(self.dueno)
        self.assertContains(self.client.get(self.url), 'Resumen')
        self.assertRedirects(self.client.post(self.url + '?paso=final', {'empresa': str(self.empresa.pk), 'accion': 'finalizar'}),
                             reverse('dashboard:index'))
        self.estado.refresh_from_db()
        self.assertEqual(self.estado.estado, 'completado')
        self.assertContains(self.client.get(reverse('dashboard:index')), '6 pasos pendientes')
        self.empresa.programa = Programa.MAYORISTA
        self.assertIn('mayorista', {paso.clave for paso in pendientes(self.empresa, self.estado)})
        self.assertIn('empresa', self.estado.completados)
        self.assertTrue(RegistroAuditoria.objects.filter(empresa=self.empresa, accion='Finalizó la configuración inicial').exists())

    def test_solo_dueno_y_empresa_existente(self):
        otra = Empresa.objects.create(nombre_comercial='Existente', nit='999')
        otro = get_user_model().objects.create_user('otro', empresa=otra, role='admin', es_dueno=True)
        self.client.force_login(otro)
        self.assertEqual(self.client.get(reverse('dashboard:index')).status_code, 200)
        self.assertContains(self.client.get(self.url), 'Abrir asistente')
        trabajador = get_user_model().objects.create_user('trabajador', empresa=self.empresa, role='admin')
        self.client.force_login(trabajador)
        self.assertEqual(self.client.get(self.url).status_code, 403)

    def test_mesas_en_lote_se_crean_una_sola_vez(self):
        self.confirmar_datos()
        Empresa.objects.filter(pk=self.empresa.pk).update(programa=Programa.GASTRONOMIA)
        for codigo in ('gastronomia', 'inventario', 'ventas', 'caja'):
            modulo, _ = Modulo.objects.get_or_create(codigo=codigo, defaults={'nombre': codigo})
            EmpresaModulo.objects.create(empresa=self.empresa, modulo=modulo)
        for creadas in (12, 0):
            self.assertContains(self.client.post(self.url + '?paso=restaurante', {
                'empresa': str(self.empresa.pk), 'accion': 'mesas', 'zona': 'Salón', 'cantidad': 12, 'capacidad': 4,
            }), f'Mesas nuevas: {creadas}')
        self.assertEqual(MesaSalon.objects.filter(zona__empresa=self.empresa).count(), 12)

    def test_previsualiza_sin_crear_venta(self):
        from sales.models import Sale

        self.confirmar_datos()
        ticket = self.client.get(reverse('company:onboarding_muestra', args=['ticket']))
        self.assertContains(ticket, 'ticket-pos--80')
        self.assertContains(ticket, 'Sin validez fiscal')
        pdf = self.client.get(reverse('company:onboarding_muestra', args=['carta']))
        self.assertEqual(pdf.status_code, 200)
        self.assertEqual(pdf['Content-Type'], 'application/pdf')
        self.assertTrue(pdf.content.startswith(b'%PDF'))
        self.assertFalse(Sale.objects.exists())

    def test_programas_muestran_sus_pasos_y_enlaces_existentes(self):
        self.confirmar_datos()
        for codigo in ('gastronomia', 'inventario', 'ventas', 'caja', 'reparaciones', 'clientes'):
            modulo, _ = Modulo.objects.get_or_create(codigo=codigo, defaults={'nombre': codigo})
            EmpresaModulo.objects.get_or_create(empresa=self.empresa, modulo=modulo)
        for programa, clave, titulo in (
            (Programa.TIENDA, 'tienda', 'Tienda sencilla'),
            (Programa.MAYORISTA, 'mayorista', 'Tienda mayorista'),
            (Programa.SERVICIOS, 'servicio', 'Servicio técnico'),
            (Programa.GASTRONOMIA, 'restaurante', 'Restaurante'),
        ):
            with self.subTest(programa=programa):
                Empresa.objects.filter(pk=self.empresa.pk).update(programa=programa)
                self.assertContains(self.client.get(self.url + '?paso=' + clave), f'<h1>{titulo}</h1>', html=True)

    def test_fecha_de_corte_preseleccionada_en_los_tres_bloques(self):
        self.confirmar_datos()
        self.assertEqual(self.client.post(self.url + '?paso=saldos', {
            'empresa': str(self.empresa.pk), 'accion': 'fecha', 'fecha_corte': '2026-01-01',
        }).status_code, 302)
        migraciones = reverse('company:migraciones')
        for bloque in ('cobrar', 'pagar', 'tesoreria'):
            respuesta = self.client.get(migraciones, {'apertura': bloque})
            self.assertEqual(respuesta.status_code, 200)
            form = respuesta.context['form']
            self.assertTrue(form.fields['fecha_corte'].disabled)
            self.assertEqual(form.initial['fecha_corte'].isoformat(), '2026-01-01')
            self.assertEqual(form.initial['tipo'], bloque)


class MigracionAsistenteTests(TestCase):
    def test_backfill_deja_empresas_existentes_fuera_del_ingreso_automatico(self):
        from importlib import import_module

        from django.apps import apps
        from django.db import connection

        empresa = Empresa.objects.create(nombre_comercial='Existente antes de migrar', nit='987654321')
        migracion = import_module('tenants.migrations.0011_asistente_empresa')
        migracion.marcar_existentes(apps, SimpleNamespace(connection=connection))
        estado = AsistenteEmpresa.objects.get(empresa=empresa)
        self.assertTrue(estado.anterior_al_asistente)
        self.assertEqual(estado.estado, 'completado')

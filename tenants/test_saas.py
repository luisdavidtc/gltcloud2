from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from platform_admin.models import RegistroAuditoria

from .models import Empresa, Licencia, Plan, SolicitudServicio, Suscripcion


class SaaSTests(TestCase):
    def setUp(self):
        self.empresa = Empresa.objects.create(nit='94000', nombre_comercial='Centro')
        self.otra = Empresa.objects.create(nit='95000', nombre_comercial='Norte')
        usuarios = get_user_model()
        self.dueno = usuarios.objects.create_user('centro', empresa=self.empresa, role='admin', es_dueno=True)
        self.admin = usuarios.objects.create_superuser('plataforma', 'admin@example.com', 'clave-de-prueba')

    def test_emision_activacion_y_revocacion_restringidas(self):
        url = reverse('platform_admin:saas_licencia', args=[self.empresa.pk])
        datos = {'accion': 'emitir', 'tipo': 'mensual', 'dias_gracia': 3,
                 'vence': (timezone.localtime() + timedelta(days=30)).strftime('%Y-%m-%dT%H:%M')}
        self.client.force_login(self.dueno)
        self.assertIn(self.client.post(url, datos).status_code, (302, 403))
        self.assertFalse(Licencia.objects.exists())
        self.client.force_login(self.admin)
        self.assertRedirects(self.client.post(url, datos), url)
        self.assertRedirects(self.client.post(url, {'accion': 'activar'}), url)
        licencia = Licencia.objects.get()
        self.assertEqual(licencia.estado_actual, 'activa')
        self.assertContains(self.client.post(url, {'accion': 'revocar'}), 'Confirma antes de restringir')
        self.assertRedirects(self.client.post(url, {'accion': 'revocar', 'confirmar': 'on'}), url)
        licencia.refresh_from_db()
        self.assertTrue(licencia.solo_lectura)
        self.assertEqual(RegistroAuditoria.objects.filter(modelo='tenants.Licencia', empresa=self.empresa).count(), 3)

    def test_modo_de_solo_lectura_y_solicitud_durante_vencimiento(self):
        licencia = Licencia.objects.create(empresa=self.empresa, tipo='mensual', estado='activa',
                                           vence=timezone.now() - timedelta(days=1), dias_gracia=2)
        self.assertEqual(licencia.estado_actual, 'gracia')
        Licencia.objects.filter(pk=licencia.pk).update(dias_gracia=0)
        self.client.force_login(self.dueno)
        licencia_url = reverse('tenants:saas_licencia')
        self.assertContains(self.client.get(licencia_url), 'Vencida')
        self.assertEqual(self.client.get(reverse('dashboard:index')).status_code, 200)
        self.assertRedirects(self.client.get(reverse('accounts:user_create')), licencia_url)
        self.assertRedirects(self.client.post(reverse('sales:sale_create'), {}), licencia_url)
        plan = reverse('tenants:saas_plan')
        self.assertEqual(self.client.post(plan, {'empresa': self.otra.pk, 'tipo': 'renovacion', 'detalle': 'Solicitud ajena'}).status_code, 403)
        self.assertRedirects(self.client.post(plan, {'empresa': self.empresa.pk, 'tipo': 'renovacion', 'detalle': 'Renovar'}), plan)
        solicitud = SolicitudServicio.objects.get()
        self.assertEqual(solicitud.empresa, self.empresa)
        self.client.force_login(self.admin)
        datos = {'solicitud': solicitud.pk, 'estado': 'atendida', 'respuesta': 'Respuesta de prueba'}
        self.assertEqual(self.client.post(reverse('platform_admin:saas_solicitudes', args=[self.otra.pk]), datos).status_code, 404)
        url = reverse('platform_admin:saas_solicitudes', args=[self.empresa.pk])
        self.assertRedirects(self.client.post(url, datos), url)
        self.client.force_login(self.dueno)
        self.assertContains(self.client.get(plan), 'Respuesta de prueba')

    def test_condiciones_quedan_fijas_por_suscripcion(self):
        plan = Plan.objects.create(codigo='basico', nombre_comercial='Base', precio_mensual=80000)
        contrato = Suscripcion.objects.create(plan=plan, empresa=self.empresa)
        plan.precio_mensual = 99000
        plan.save(update_fields=['precio_mensual'])
        contrato.refresh_from_db()
        self.assertEqual(contrato.condiciones_contratadas['precio_mensual'], '80000')

    def test_catalogo_api_cuota_revocacion_y_exportacion_aislada(self):
        import json
        import os
        import re
        from unittest.mock import patch

        from inventory.models import Category, Product
        from platform_admin.models import EmpresaModulo, Modulo

        modulo, _ = Modulo.objects.get_or_create(codigo='inventario', defaults={'nombre': 'Inventario'})
        for empresa, nombre in ((self.empresa, 'Visible local'), (self.otra, 'Oculto de otra empresa')):
            EmpresaModulo.objects.create(empresa=empresa, modulo=modulo)
            categoria = Category.objects.create(empresa=empresa, nombre='Catálogo')
            producto = Product.objects.create(empresa=empresa, categoria=categoria, codigo='A1', nombre=nombre)
            producto.para_empresa(empresa)
        plan = Plan.objects.create(codigo='basico', max_api_por_dia=1)
        Suscripcion.objects.create(empresa=self.empresa, plan=plan, estado='activa')
        Licencia.objects.create(empresa=self.empresa, tipo='perpetua', estado='activa')
        panel = reverse('tenants:saas_api')
        ruta = reverse('tenants:saas_api_productos')
        self.client.force_login(self.dueno)
        with patch.dict(os.environ, {'SAAS_API_HABILITADA': '1'}):
            alta = self.client.post(panel, {
                'empresa': self.empresa.pk, 'accion': 'crear', 'nombre': 'Integración',
                'vence': (timezone.localtime() + timedelta(days=1)).strftime('%Y-%m-%dT%H:%M'),
            })
            self.assertEqual(alta.status_code, 200)
            clave = re.search(r'<code class="text-break">([^<]+)', alta.content.decode()).group(1)
            self.assertNotContains(self.client.get(panel), clave)
            datos = self.client.get(ruta, HTTP_AUTHORIZATION='Bearer ' + clave).json()
            self.assertEqual([item['nombre'] for item in datos['resultados']], ['Visible local'])
            self.assertNotIn('stock', datos['resultados'][0])
            self.assertEqual(self.client.get(ruta, HTTP_AUTHORIZATION='Bearer ' + clave).status_code, 429)
            self.assertRedirects(self.client.post(panel, {
                'empresa': self.empresa.pk, 'accion': 'revocar', 'selector': clave.split('.')[0],
            }), panel)
            self.assertEqual(self.client.get(ruta, HTTP_AUTHORIZATION='Bearer ' + clave).status_code, 401)
        self.assertEqual(self.client.get(ruta).status_code, 404)
        exportado = self.client.get(reverse('tenants:saas_exportar_catalogo'))
        filas = json.loads(b''.join(exportado.streaming_content))
        self.assertEqual([fila['nombre'] for fila in filas], ['Visible local'])
        self.assertIn('stock', filas[0])
        csv = self.client.get(reverse('tenants:saas_exportar_formato', args=['csv']))
        self.assertIn(b'Visible local', b''.join(csv.streaming_content))
        xlsx = self.client.get(reverse('tenants:saas_exportar_formato', args=['xlsx']))
        from io import BytesIO

        from openpyxl import load_workbook

        with BytesIO(b''.join(xlsx.streaming_content)) as contenido:
            libro = load_workbook(contenido, read_only=True)
            self.assertEqual(list(libro.active.values)[1][1], 'Visible local')
            libro.close()


    def test_variable_local_herencia_y_aviso(self):
        from .saas_services import dias_aviso

        self.empresa.empresa_principal = self.otra
        self.empresa.save(update_fields=['empresa_principal'])
        self.otra.dias_aviso_licencia = 7
        self.otra.save(update_fields=['dias_aviso_licencia'])
        self.empresa.refresh_from_db()
        self.assertEqual(dias_aviso(self.empresa), (7, 'Empresa matriz'))
        Licencia.objects.create(empresa=self.empresa, tipo='mensual', estado='activa',
                               vence=timezone.now() + timedelta(days=3))
        self.client.force_login(self.dueno)
        self.assertContains(self.client.get(reverse('dashboard:index')), 'La licencia vence')
        url = reverse('tenants:saas_variables')
        self.assertRedirects(self.client.post(url, {'empresa': self.empresa.pk, 'dias': 0}), url)
        self.assertNotContains(self.client.get(reverse('dashboard:index')), 'La licencia vence')
        self.assertRedirects(self.client.post(url, {'empresa': self.empresa.pk, 'dias': ''}), url)
        self.assertContains(self.client.get(reverse('dashboard:index')), 'La licencia vence')

    def test_pago_manual_cifrado_idempotente_con_conciliacion(self):
        import os
        from unittest.mock import patch

        from cryptography.fernet import Fernet
        from django.core.files.uploadedfile import SimpleUploadedFile

        from .models import PagoSuscripcion

        plan = Plan.objects.create(codigo='basico', precio_mensual=80000)
        contrato = Suscripcion.objects.create(empresa=self.empresa, plan=plan)
        self.client.force_login(self.dueno)
        url = reverse('tenants:saas_pagos')
        archivo = b'%PDF-1.4 test'
        with patch.dict(os.environ, {'SAAS_PAGOS_CLAVE': Fernet.generate_key().decode()}):
            for referencia in ('ref-1', 'REF-1'):
                self.assertRedirects(self.client.post(url, {
                    'empresa': self.empresa.pk, 'medio': 'transferencia', 'referencia': referencia,
                    'valor_cop': '80000', 'comprobante': SimpleUploadedFile('pago.pdf', archivo),
                }), url)
            pago = PagoSuscripcion.objects.get()
            self.assertEqual(pago.suscripcion, contrato)
            self.assertNotIn(archivo, bytes(pago.comprobante))
            self.client.force_login(self.admin)
            descarga = reverse('platform_admin:saas_comprobante', args=[self.empresa.pk, pago.pk])
            self.assertEqual(self.client.get(descarga).content, archivo)
            self.assertEqual(self.client.get(reverse('platform_admin:saas_comprobante', args=[self.otra.pk, pago.pk])).status_code, 404)
            conciliar = reverse('platform_admin:saas_pagos', args=[self.empresa.pk])
            self.assertRedirects(self.client.post(conciliar, {
                'pago': pago.pk, 'estado': 'aprobado', 'observacion': 'Confirmado en el extracto',
            }), conciliar)
            pago.refresh_from_db()
            self.assertEqual(pago.estado, 'aprobado')

    def test_cupo_de_usuario_propio_impide_altas_y_reactivaciones(self):
        from .saas_services import guardar_usuario_local

        plan = Plan.objects.create(codigo='basico', max_usuarios=1)
        Suscripcion.objects.create(empresa=self.empresa, plan=plan, estado='activa')
        Licencia.objects.create(empresa=self.empresa, tipo='perpetua', estado='activa')
        usuario = get_user_model()(username='local-creado', empresa=self.empresa, is_active=True)
        with self.assertRaisesMessage(ValueError, 'límite de usuarios'):
            guardar_usuario_local(usuario)
        usuario.is_active = False
        guardar_usuario_local(usuario)
        usuario.is_active = True
        with self.assertRaisesMessage(ValueError, 'límite de usuarios'):
            guardar_usuario_local(usuario)
        usuario.refresh_from_db()
        self.assertFalse(usuario.is_active)
        self.dueno.first_name = 'Nombre corregido'
        guardar_usuario_local(self.dueno)

    def test_centro_de_variables_y_auditoria_del_local(self):
        from platform_admin.models import EmpresaModulo, Modulo

        self.client.force_login(self.dueno)
        ruta = reverse('tenants:saas_variables')
        respuesta = self.client.get(ruta)
        self.assertContains(respuesta, 'Variables del sistema')
        self.assertNotContains(respuesta, reverse('inventory:configuracion'))
        self.assertNotContains(respuesta, reverse('accounting:configuracion'))

        modulo, _ = Modulo.objects.get_or_create(codigo='inventario', defaults={'nombre': 'Inventario'})
        EmpresaModulo.objects.create(empresa=self.empresa, modulo=modulo)
        RegistroAuditoria.objects.create(
            empresa=self.otra, usuario=self.admin, modelo='tenants.Empresa', objeto_id=str(self.otra.pk),
            accion='Cambió el aviso de licencia SaaS', valor_nuevo={'dias': 89},
        )
        self.assertRedirects(self.client.post(ruta, {'empresa': self.empresa.pk, 'dias': 0}), ruta)
        respuesta = self.client.get(ruta)
        self.assertContains(respuesta, reverse('inventory:configuracion'))
        self.assertContains(respuesta, '<td>0</td>', html=True)
        self.assertNotContains(respuesta, '<td>89</td>', html=True)
        self.assertRedirects(self.client.get(reverse('core:en_desarrollo', args=['config-variables'])), ruta)

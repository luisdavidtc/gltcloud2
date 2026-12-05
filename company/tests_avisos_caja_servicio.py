from unittest.mock import patch

from django.test import RequestFactory
from django.urls import reverse

from cashregister.denominations import DENOMINACIONES
from cashregister.views import cash_open
from clients.models import Client
from company.forms import CompanyForm
from company.tests_tesoreria import TesoreriaBase
from platform_admin.models import EmpresaModulo, Modulo
from repairs.models import RepairOrder


class AvisosCajaServicioTests(TesoreriaBase):
    def test_apertura_solo_programa_aviso_una_vez(self):
        data = {f'cantidad_{d}': '0' for d in DENOMINACIONES}

        def abrir():
            request = RequestFactory().post('/caja/abrir/', data)
            request.user, request.empresa, request.rol_en_empresa = self.cajero, self.empresa, 'cajero'
            return cash_open(request)

        with patch('cashregister.notificaciones.notificar_apertura') as avisar:
            with self.captureOnCommitCallbacks(execute=True):
                respuesta = abrir()
                self.assertEqual(respuesta.status_code, 200)
                self.assertIn(b'"ok": true', respuesta.content)
                self.assertIn(b'"ya_abierta": true', abrir().content)
            avisar.assert_called_once()

    @patch.dict('os.environ', {'WHATSAPP_CLOUD_SERVICE_READY_TEMPLATE': 'orden_lista'})
    def test_servicio_respeta_modulo_y_destinatarios(self):
        modulo, _ = Modulo.objects.get_or_create(codigo='reparaciones', defaults={'nombre': 'Reparaciones'})
        permiso, _ = EmpresaModulo.objects.update_or_create(
            empresa=self.empresa, modulo=modulo, defaults={'activo': False},
        )
        self.admin.es_dueno = True
        self.admin.save(update_fields=['es_dueno'])
        self.company.preferencias_notificaciones = {
            'correo': {'activo': True, 'eventos': ['servicio_listo']},
            'whatsapp': {'activo': True, 'eventos': ['servicio_listo_cliente']},
        }
        self.company.save(update_fields=['preferencias_notificaciones'])
        self.assertNotIn('servicio_listo', dict(CompanyForm(instance=self.company).fields['eventos_correo'].choices))
        cliente = Client.objects.create(
            empresa=self.empresa, nombre='Ana', documento='111', email='ana@example.com', telefono='3001234567',
        )
        orden = RepairOrder.objects.create(
            empresa=self.empresa, cliente=cliente, equipo='Celular', falla_reportada='Pantalla',
            estado=RepairOrder.Estado.EN_REPARACION,
        )
        self.entrar(self.admin)
        url = reverse('repairs:order_update_status', args=[orden.pk])
        with patch('company.notificaciones_operativas._correo') as correo, patch(
            'company.notificaciones_operativas.whatsapp.disponible', return_value=True,
        ), patch('company.notificaciones_operativas.whatsapp.enviar_plantilla_texto') as whatsapp:
            from company.notificaciones_operativas import avisar_servicio_listo

            avisar_servicio_listo(orden)
            correo.assert_not_called()
            whatsapp.assert_not_called()
            permiso.activo = True
            permiso.save(update_fields=['activo'])
            self.assertIn('servicio_listo', dict(CompanyForm(instance=self.company).fields['eventos_correo'].choices))
            with self.captureOnCommitCallbacks(execute=True):
                self.client.post(url, {'nuevo_estado': RepairOrder.Estado.REPARADO})
                self.client.post(url, {'nuevo_estado': RepairOrder.Estado.REPARADO})
            orden.refresh_from_db()
            self.assertEqual(orden.estado, RepairOrder.Estado.REPARADO)
            correo.assert_called_once()
            self.assertEqual(correo.call_args.args[0], self.admin.email)
            whatsapp.assert_called_once()
            self.assertEqual(whatsapp.call_args.args[:3], ('573001234567', 'orden_lista', 'es_CO'))

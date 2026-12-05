from unittest.mock import patch

from ingresos_egresos.models import Gasto, IngresoCliente

from django.urls import reverse

from company.forms import CompanyForm
from company.models import MovimientoMetodoPago
from company.notificaciones_operativas import avisar_dueno
from company.tests_tesoreria import TesoreriaBase
from ingresos_egresos.tests import BaseIE
from platform_admin.models import EmpresaModulo, Modulo


class AvisosYComprobantesBancoTests(TesoreriaBase):
    def test_preferencias_y_destinatario(self):
        self.admin.es_dueno = True
        self.admin.save(update_fields=['es_dueno'])
        form = CompanyForm({
            'nombre_comercial': self.company.nombre_comercial,
            'simbolo_moneda': '$',
            'pais': 'Colombia',
            'moneda': self.company.moneda,
            'idioma': self.company.idioma,
            'zona_horaria': self.company.zona_horaria,
            'configurar_notificaciones': '1',
            'notificar_correo': 'on',
            'eventos_correo': ['banco'],
            'eventos_whatsapp': ['egreso'],
        }, instance=self.company)
        self.assertTrue(form.is_valid(), form.errors)
        form.save()
        with patch('company.notificaciones_operativas._correo') as correo:
            avisar_dueno(self.empresa, 'egreso', 'Egreso', 'Detalle')
            correo.assert_not_called()
            avisar_dueno(self.empresa, 'banco', 'Ingreso a banco', 'Detalle')
            correo.assert_called_once_with(self.admin.email, 'Ingreso a banco', 'Tienda\n\nDetalle')

    def test_movimiento_abre_modal_y_protege_comprobante(self):
        self.entrar(self.admin)
        banco = self.metodo('banco-bancolombia')
        crear = reverse('company:metodo_pago_movimiento_crear', args=[banco.pk])
        with patch('company.notificaciones_operativas.avisar_dueno') as avisar:
            with self.captureOnCommitCallbacks(execute=True):
                respuesta = self.client.post(crear, {'tipo': 'ingreso', 'valor': '50000', 'concepto': 'Aporte'})
            avisar.assert_called_once()
        movimiento = MovimientoMetodoPago.objects.get(metodo=banco)
        self.assertContains(self.client.get(respuesta.url), f'?comprobante={movimiento.pk}')
        url = reverse('company:metodo_pago_movimientos', args=[banco.pk])
        ticket = self.client.get(f'{url}?comprobante={movimiento.pk}')
        self.assertContains(ticket, movimiento.concepto)
        self.assertContains(ticket, 'Tienda')
        pdf = self.client.get(f'{url}?comprobante={movimiento.pk}&formato=pdf')
        self.assertEqual(pdf['Content-Type'], 'application/pdf')
        ajeno = reverse('company:metodo_pago_movimientos', args=[self.metodo('addi').pk])
        self.assertEqual(self.client.get(f'{ajeno}?comprobante={movimiento.pk}').status_code, 404)


class ComprobanteIngresoTests(BaseIE):
    def test_ingreso_comprobante_en_otra_pestana(self):
        modulo, _ = Modulo.objects.get_or_create(codigo='ingresos', defaults={'nombre': 'Ingresos'})
        EmpresaModulo.objects.update_or_create(empresa=self.empresa, modulo=modulo, defaults={'activo': True})
        self.client.force_login(self.user)
        sesion = self.client.session
        sesion['empresa_activa_id'] = self.empresa.pk
        sesion.save()
        url = reverse('ingresos_egresos:ingreso_create')
        with patch('company.notificaciones_operativas.avisar_dueno') as avisar:
            with self.captureOnCommitCallbacks(execute=True):
                ticket = self.client.post(url, {
                    'cliente': self.cliente.pk, 'metodo_pago': self.efectivo.pk, 'valor': '50000',
                    'concepto': 'Pago cliente', 'destino': 'saldo', 'fecha': self.hoy.isoformat(),
                    'abrir_comprobante': '1', 'referencia': 'ingreso-comprobante',
                }, follow=True)
            avisar.assert_called_once()
        ingreso = IngresoCliente.objects.get(empresa=self.empresa)
        self.assertContains(ticket, ingreso.numero)
        self.assertContains(ticket, 'Tienda')
        self.assertContains(ticket, self.cliente.nombre_completo)

    def test_egreso_abre_modal_y_descarga_pdf(self):
        modulo, _ = Modulo.objects.get_or_create(codigo='egresos', defaults={'nombre': 'Egresos'})
        EmpresaModulo.objects.update_or_create(empresa=self.empresa, modulo=modulo, defaults={'activo': True})
        self.client.force_login(self.user)
        sesion = self.client.session
        sesion['empresa_activa_id'] = self.empresa.pk
        sesion.save()
        self.ingreso()
        with patch('company.notificaciones_operativas.avisar_dueno') as avisar:
            with self.captureOnCommitCallbacks(execute=True):
                detalle = self.client.post(reverse('ingresos_egresos:gasto_create'), {
                    'nueva_categoria': 'Papelería', 'descripcion': 'Inventario de oficina', 'valor': '10000',
                    'metodo_pago': self.efectivo.pk, 'fecha': self.hoy.isoformat(), 'referencia': 'gasto-comprobante',
                }, follow=True)
            avisar.assert_called_once()
        self.assertContains(detalle, 'modalComprobanteTesoreria')
        gasto = Gasto.objects.get(empresa=self.empresa)
        url = reverse('ingresos_egresos:gasto_detail', args=[gasto.pk])
        respuesta = self.client.get(f'{url}?comprobante=1&formato=pdf&descargar=1')
        self.assertEqual(respuesta['Content-Type'], 'application/pdf')
        self.assertIn('attachment', respuesta['Content-Disposition'])

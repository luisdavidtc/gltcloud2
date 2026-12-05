from django.contrib.auth import get_user_model
from django.urls import reverse

from clients.models import Client
from ingresos_egresos.tests import BaseIE
from platform_admin.models import EmpresaModulo, Modulo


class SaldosClientePOSTests(BaseIE):
    def test_saldo_a_favor_y_cartera_separados_por_empresa(self):
        self.ingreso(valor='25000')
        self.credito(total='100000')
        modulo, _ = Modulo.objects.get_or_create(codigo='ventas', defaults={'nombre': 'Ventas'})
        EmpresaModulo.objects.update_or_create(empresa=self.empresa, modulo=modulo, defaults={'activo': True})
        vendedor = get_user_model().objects.create_user('vendedor-saldos', empresa=self.empresa, role='vendedor')
        self.client.force_login(vendedor)
        url = reverse('sales:client_search')
        respuesta = self.client.get(url, {'saldo_cliente': self.cliente.pk})
        self.assertEqual(respuesta.status_code, 200)
        self.assertEqual(respuesta.json(), {'saldo_favor': '25000.00', 'credito_pendiente': '100000.00'})
        ajeno = Client.objects.create(empresa=self.otra, nombre='Ajeno', documento='777')
        self.assertEqual(self.client.get(url, {'saldo_cliente': ajeno.pk}).status_code, 404)
        self.assertEqual(self.client.get(url, {'saldo_cliente': 'x'}).status_code, 400)

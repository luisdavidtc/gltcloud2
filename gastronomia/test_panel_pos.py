from django.urls import reverse

from core.modulos import DEPENDENCIAS_GASTRONOMIA
from inventory.tests_kardex import BaseKardex
from platform_admin.models import EmpresaModulo, Modulo
from sales.models import Sale

from .models import ComandaSalon, ConfiguracionGastronomica, PedidoSalon


class VentaAmbulanteTests(BaseKardex):
    def test_enlace_pos_cobra_emite_documento_y_descuenta_stock(self):
        for codigo in {'gastronomia', *DEPENDENCIAS_GASTRONOMIA}:
            modulo, _ = Modulo.objects.get_or_create(codigo=codigo, defaults={'nombre': codigo})
            EmpresaModulo.objects.update_or_create(modulo=modulo, empresa=self.matriz, defaults={'activo': True})
        ConfiguracionGastronomica.objects.create(empresa=self.matriz, modalidades=['ambulante'])
        pos = reverse('sales:sale_create')
        panel = self.client.get(reverse('gastronomia:panel'))
        self.assertContains(panel, pos)
        self.assertContains(panel, 'Venta rápida')
        self.assertEqual(self.client.get(pos).status_code, 200)
        self.comprar(4, 1000)
        antes = self.pe().stock
        venta = self.vender(cantidad=2)
        self.assertEqual(venta.estado, Sale.Estado.COMPLETADA)
        self.assertTrue(venta.numero_factura)
        self.assertEqual(self.pe().stock, antes - 2)
        self.assertFalse(PedidoSalon.objects.filter(empresa=self.matriz).exists())
        self.assertFalse(ComandaSalon.objects.filter(pedido__empresa=self.matriz).exists())

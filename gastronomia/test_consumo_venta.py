from decimal import Decimal

from django.urls import reverse

from inventory.models import Product
from inventory.tests_kardex import BaseKardex
from platform_admin.models import EmpresaModulo, Modulo
from sales.models import Sale

from .consumo_venta import movimientos_receta
from .recetas import publicar_receta


class ConsumoRecetaVentaTests(BaseKardex):
    def test_venta_de_plato_descuenta_insumo_y_anulacion_reintegra(self):
        modulo, _ = Modulo.objects.get_or_create(codigo='gastronomia', defaults={'nombre': 'Gastronomía'})
        EmpresaModulo.objects.update_or_create(empresa=self.matriz, modulo=modulo, defaults={'activo': True})
        plato = Product.objects.create(
            empresa=self.matriz, categoria=self.producto.categoria, nombre='Plato preparado',
            codigo='REC-POS', inventariable=False,
        )
        producto_empresa = plato.para_empresa(self.matriz)
        ingrediente = self.pe()
        publicar_receta(self.matriz, self.dueno, producto_empresa.pk, [
            {'ingrediente': ingrediente, 'cantidad': Decimal(2), 'unidad': ingrediente.producto.unidad_medida},
        ], porciones=1, minutos=0, instrucciones='')
        datos = {
            'origen': 'pos', 'cliente': self.cliente.pk, 'descuento_porcentaje': '0',
            'producto_id': [plato.pk], 'cantidad': ['3'], 'precio_unitario': ['2000'],
            'descuento_item': ['0'], 'pago_metodo': [self.efectivo.pk], 'pago_valor': ['6000'],
        }
        stock = ingrediente.stock
        self.assertEqual(self.client.post(reverse('sales:sale_create'), datos).status_code, 302)
        venta = Sale.objects.get(empresa=self.matriz)
        self.assertEqual(self.pe().stock, stock - 6)
        self.assertEqual(movimientos_receta(venta).get().cantidad, Decimal('-6'))
        datos['cantidad'] = ['100']
        datos['pago_valor'] = ['200000']
        self.client.post(reverse('sales:sale_create'), datos)
        self.assertEqual(Sale.objects.filter(empresa=self.matriz).count(), 1)
        self.assertEqual(self.pe().stock, stock - 6)
        self.client.post(reverse('sales:sale_void', args=[venta.pk]), {
            'motivo': 'Anulación de prueba', 'confirmar': 'on',
        })
        self.assertEqual(self.pe().stock, stock)

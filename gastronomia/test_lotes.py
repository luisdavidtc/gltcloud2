from datetime import timedelta
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.http import Http404
from django.urls import reverse
from django.utils import timezone

from inventory.bodegas import conciliar_producto, principal_de
from platform_admin.models import EmpresaModulo, Modulo, RegistroAuditoria
from tienda.tests import TiendaBase

from .lotes import guardar_lote, proponer_fefo
from .models import LoteGastronomico


class LotesTests(TiendaBase):
    def setUp(self):
        super().setUp()
        self.entrar(self.admin_a, self.a)
        for empresa in (self.a, self.b):
            EmpresaModulo.objects.create(empresa=empresa, modulo=Modulo.objects.get(codigo='gastronomia'))
        self.bodega = principal_de(self.a)
        self.pe = self.pa_visible
        self.existencia = conciliar_producto(self.a, self.pe.producto, self.pe.stock)[self.bodega.pk]
        self.hoy = timezone.localdate()

    def registrar(self, codigo, cantidad, dias, **extra):
        return guardar_lote(
            self.a, self.admin_a, self.existencia.pk, codigo=codigo, cantidad=Decimal(cantidad),
            elaboracion=None, vencimiento=self.hoy + timedelta(days=dias), **extra,
        )

    def test_fefo_ignora_vencidos_y_respeta_orden_sin_mutar_inventario(self):
        self.registrar('vencido', '1', -1)
        lejano = self.registrar('lejano', '1', 14)
        cercano = self.registrar('cercano', '1', 3)
        self.assertEqual(proponer_fefo(self.a, self.existencia.pk, Decimal('2')),
                         [(cercano, Decimal('1')), (lejano, Decimal('1'))])
        with self.assertRaisesMessage(ValidationError, 'suficiente stock'):
            proponer_fefo(self.a, self.existencia.pk, Decimal('3'))
        self.assertEqual(self.stock(self.pe), Decimal('3'))
        self.assertTrue(RegistroAuditoria.objects.filter(empresa=self.a, modelo='gastronomia.LoteGastronomico').exists())
        listado = self.client.get(reverse('gastronomia:lotes'))
        self.assertContains(listado, 'Próximo a vencer')
        self.assertContains(listado, 'Vencido')

    def test_desbalance_se_bloquea_y_correccion_no_crea_stock(self):
        lote = self.registrar('A', '3', 3)
        with self.assertRaisesMessage(ValidationError, 'stock físico'):
            self.registrar('B', '1', 5)
        self.existencia.stock = Decimal('1')
        self.existencia.save(update_fields=['stock'])
        with self.assertRaisesMessage(ValidationError, 'no cuadran'):
            proponer_fefo(self.a, self.existencia.pk, Decimal('1'))
        self.registrar('A', '2', 3, lote_id=lote.pk)
        self.registrar('A', '1', 3, lote_id=lote.pk)
        self.assertEqual(proponer_fefo(self.a, self.existencia.pk, Decimal('1')), [(lote, Decimal('1'))])
        with self.assertRaisesMessage(ValidationError, 'precisión'):
            self.registrar('A', '0.1', 3, lote_id=lote.pk)

    def test_formulario_no_permite_ver_o_asociar_bodega_ajena(self):
        formulario = {
            'existencia': self.existencia.pk, 'codigo': 'Desde formulario', 'cantidad': 1,
            'vencimiento': self.hoy.isoformat(),
        }
        self.assertEqual(self.client.post(reverse('gastronomia:lote_nuevo'), formulario).status_code, 302)
        lote = LoteGastronomico.objects.get()
        self.entrar(self.admin_b, self.b)
        self.assertEqual(self.client.get(reverse('gastronomia:lote_editar', args=[lote.pk])).status_code, 404)
        self.assertContains(self.client.post(reverse('gastronomia:lote_nuevo'), formulario), 'opción válida')
        with self.assertRaises(Http404):
            proponer_fefo(self.b, self.existencia.pk, Decimal('1'))

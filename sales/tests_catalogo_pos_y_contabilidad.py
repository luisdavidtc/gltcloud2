from django.contrib.auth import get_user_model
from django.urls import reverse

from accounting.models import AsientoContable, ConfiguracionContable, IntegracionContable
from accounting.services import sembrar_plan_cuentas
from ingresos_egresos import services
from ingresos_egresos.tests import BaseIE
from inventory.models import Category, Product
from platform_admin.models import EmpresaModulo, Modulo


class CatalogoPOSYContabilidadTests(BaseIE):
    def _modulo(self, codigo):
        modulo, _ = Modulo.objects.get_or_create(codigo=codigo, defaults={'nombre': codigo})
        EmpresaModulo.objects.update_or_create(empresa=self.empresa, modulo=modulo, defaults={'activo': True})

    def test_orden_del_catalogo_antes_de_paginar(self):
        self._modulo('ventas')
        vendedor = get_user_model().objects.create_user('vendedor-catalogo', empresa=self.empresa, role='vendedor')
        self.client.force_login(vendedor)
        categoria = Category.objects.create(empresa=self.empresa, nombre='Catálogo')
        zebra = Product.objects.create(empresa=self.empresa, categoria=categoria, nombre='Zebra', codigo='ZB')
        alfa = Product.objects.create(empresa=self.empresa, categoria=categoria, nombre='Alfa', codigo='AL')
        for producto, stock in ((zebra, 12), (alfa, 3)):
            existencia = producto.para_empresa(self.empresa)
            existencia.stock = stock
            existencia.save(update_fields=['stock'])
        url = reverse('sales:product_search')
        for orden, primer_id in (('nombre', alfa.pk), ('modificacion', alfa.pk), ('stock', zebra.pk)):
            respuesta = self.client.get(url, {'page': 1, 'por_pagina': 1, 'orden': orden})
            self.assertEqual(respuesta.status_code, 200)
            self.assertEqual(respuesta.json()['resultados'][0]['id'], primer_id)
        zebra.nombre = 'Zebra actualizada'
        zebra.save(update_fields=['nombre'])
        respuesta = self.client.get(url, {'page': 1, 'por_pagina': 1, 'orden': 'modificacion'})
        self.assertEqual(respuesta.json()['resultados'][0]['id'], zebra.pk)

    def test_ingreso_y_gasto_generan_asientos_cuadrados_con_switch_activo(self):
        self._modulo('contabilidad')
        sembrar_plan_cuentas(self.empresa)
        cfg = ConfiguracionContable.objects.get(empresa=self.empresa)
        cfg.cuentas_integraciones = {'saldo_favor': cfg.cuenta_proveedores_id, 'gastos': cfg.cuenta_costo_ventas_id}
        cfg.save(update_fields=['cuentas_integraciones'])
        self.ingreso()
        self.assertFalse(IntegracionContable.objects.filter(empresa=self.empresa).exists())
        self.company.cuentas_contables_activas = self.company.asientos_automaticos_activos = True
        self.company.save(update_fields=['cuentas_contables_activas', 'asientos_automaticos_activos'])
        with self.captureOnCommitCallbacks(execute=True):
            ingreso, _ = self.ingreso(valor='15000')
            gasto, _ = services.registrar_gasto(
                self.empresa, self.user, categoria_id=services.categorias_de(self.empresa).first().pk,
                descripcion='Papelería', valor='3500', fecha=self.hoy, metodo_id=self.efectivo.pk,
            )
        for documento in (ingreso, gasto):
            asiento = AsientoContable.objects.get(
                empresa=self.empresa, origen_modelo=documento._meta.label, origen_id=documento.pk,
            )
            self.assertEqual(sum(linea.debito for linea in asiento.lineas.all()), documento.valor)
            self.assertEqual(sum(linea.credito for linea in asiento.lineas.all()), documento.valor)
        self.assertEqual(AsientoContable.objects.filter(empresa=self.empresa).count(), 2)

    def test_compra_precarga_al_dueno_de_la_empresa(self):
        self._modulo('compras')
        dueno = get_user_model().objects.create_user(
            'dueno-compra', empresa=self.empresa, es_dueno=True, role='admin',
        )
        self.client.force_login(dueno)
        respuesta = self.client.get(reverse('purchases:purchase_create'))
        self.assertEqual(respuesta.status_code, 200)
        self.assertEqual(respuesta.context['responsable_activo_predeterminado'], dueno.username)
        self.assertContains(respuesta, f'value="{dueno.username}"')

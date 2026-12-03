from types import SimpleNamespace

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounting.models import AsientoContable, ConfiguracionContable, IntegracionContable
from accounting.services import sembrar_plan_cuentas
from core.modulos import asientos_automaticos_habilitados, modulos_activos_codigos
from platform_admin.models import EmpresaModulo, Modulo
from tenants.models import Empresa

from .forms import CompanyForm
from .models import Company, MovimientoMetodoPago


class InterruptoresContabilidadTests(TestCase):
    def setUp(self):
        self.empresa = Empresa.objects.create(nombre_comercial='Interruptores', nit='INT-CONTA', estado='activa')
        self.otra = Empresa.objects.create(nombre_comercial='Otra empresa', nit='INT-OTRA', estado='activa')
        self.usuario = get_user_model().objects.create_user('interruptores-admin', role='admin', es_dueno=True,
                                                          empresa=self.empresa)
        modulo, _ = Modulo.objects.get_or_create(codigo='contabilidad', defaults={'nombre': 'Contabilidad'})
        for empresa in (self.empresa, self.otra):
            EmpresaModulo.objects.create(empresa=empresa, modulo=modulo, activo=True)
        self.company = Company.para_empresa(self.empresa)
        self.client.force_login(self.usuario)

    def guardar_estado(self, cuentas, asientos):
        self.company.cuentas_contables_activas = cuentas
        self.company.asientos_automaticos_activos = asientos
        self.company.save(update_fields=['cuentas_contables_activas', 'asientos_automaticos_activos'])

    def test_tres_estados_y_contabilizacion_real_de_tesoreria(self):
        sembrar_plan_cuentas(self.empresa)
        cfg = ConfiguracionContable.objects.get(empresa=self.empresa)
        cfg.inicio_integraciones = timezone.localdate()
        cfg.cuentas_integraciones = {'puente_bancos': cfg.cuenta_ingresos_ventas_id}
        cfg.save(update_fields=['inicio_integraciones', 'cuentas_integraciones'])
        banco = self.company.metodos_pago.create(nombre='Banco de prueba', afecta_caja=False)
        url = reverse('accounting:dashboard')
        self.assertFalse(self.company.cuentas_contables_activas)
        for cuentas, asientos in ((False, False), (True, False), (True, True)):
            with self.subTest(cuentas=cuentas, asientos=asientos):
                self.guardar_estado(cuentas, asientos)
                self.assertEqual('contabilidad' in modulos_activos_codigos(SimpleNamespace(empresa=self.empresa)), cuentas)
                self.assertEqual(asientos_automaticos_habilitados(self.empresa), asientos)
                self.assertEqual(self.client.get(url).status_code, 200 if cuentas else 403)
                with self.captureOnCommitCallbacks(execute=True):
                    movimiento = MovimientoMetodoPago.objects.create(
                        metodo=banco, fecha=timezone.localdate(), tipo='ingreso', valor=8000,
                        concepto='Prueba de interruptores', usuario=self.usuario,
                    )
                eventos = IntegracionContable.objects.filter(fuente='company.MovimientoMetodoPago', origen_id=movimiento.pk)
                self.assertEqual(eventos.exists(), asientos)
                if asientos:
                    asiento = eventos.get().asiento
                    self.assertIsNotNone(asiento)
                    self.assertEqual(sum(linea.debito for linea in asiento.lineas.all()), 8000)
                    self.assertEqual(sum(linea.credito for linea in asiento.lineas.all()), 8000)
        self.guardar_estado(False, False)
        self.assertEqual(AsientoContable.objects.filter(empresa=self.empresa).count(), 1)
        self.assertFalse(asientos_automaticos_habilitados(self.otra))

    def test_formulario_apaga_asientos_aunque_vengan_marcados(self):
        self.guardar_estado(True, True)
        url = reverse('company:config')
        self.assertContains(self.client.get(url), 'Activar cuentas contables')
        form = CompanyForm(instance=self.company)
        datos = {clave: valor for clave, valor in form.initial.items() if valor is not None}
        datos.update(seccion='empresa', asientos_automaticos_activos='on')
        datos.pop('cuentas_contables_activas', None)
        self.assertEqual(self.client.post(url, datos).status_code, 302)
        self.company.refresh_from_db()
        self.assertFalse(self.company.cuentas_contables_activas)
        self.assertFalse(self.company.asientos_automaticos_activos)

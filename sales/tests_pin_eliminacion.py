from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from cashregister.denominations import DENOMINACIONES
from cashregister.models import CajaConfigurada, CashSession
from platform_admin.models import EmpresaModulo, Modulo
from tenants.models import Empresa


class PinEliminacionTests(TestCase):
    def setUp(self):
        self.empresa = Empresa.objects.create(nombre_comercial='POS de prueba', nit='409831', estado='activa')
        usuarios = get_user_model().objects
        self.dueno = usuarios.create_user(
            'dueno-pin', password='Contraseña de prueba', empresa=self.empresa, role='admin', es_dueno=True,
        )
        self.admin = usuarios.create_user('admin-pin', empresa=self.empresa, role='admin')
        self.operador = usuarios.create_user('operador-pin', empresa=self.empresa, role='vendedor')
        modulo, _ = Modulo.objects.get_or_create(codigo='caja', defaults={'nombre': 'Caja'})
        EmpresaModulo.objects.update_or_create(empresa=self.empresa, modulo=modulo, defaults={'activo': True})
        self.caja = CajaConfigurada.objects.create(empresa=self.empresa, nombre='Mostrador', responsable=self.operador)
        self.sesion = CashSession.objects.create(
            empresa=self.empresa, usuario=self.operador, caja=self.caja, saldo_inicial=0,
            apertura_denominaciones={str(valor): 0 for valor in DENOMINACIONES},
        )

    def fijar_pin(self):
        self.client.force_login(self.dueno)
        respuesta = self.client.post(reverse('accounts:seguridad_pin_pos'), {
            'contrasena': 'Contraseña de prueba', 'pin': '0482', 'confirmar_pin': '0482',
        })
        self.assertEqual(respuesta.status_code, 302)
        self.dueno.refresh_from_db()
        self.assertTrue(self.dueno.pin_pos_hash.startswith('bcrypt_sha256$'))

    def validar(self, pin, caja_id):
        return self.client.post(reverse('validar_pin_eliminacion'), {
            'pin': pin, 'caja_id': caja_id,
        }, content_type='application/json')

    def test_pin_bloquea_la_caja_despues_de_tres_intentos_y_expira(self):
        self.fijar_pin()
        self.client.force_login(self.operador)
        self.assertTrue(self.caja.requiere_pin_eliminacion)
        self.assertEqual(self.validar(None, self.caja.pk).json(), {'valido': False, 'requiere_pin': True})
        historial = self.caja.historial.count()
        for _ in range(2):
            self.assertFalse(self.validar('0000', self.caja.pk).json()['valido'])
        bloqueado = self.validar('0000', self.caja.pk)
        self.assertEqual(bloqueado.status_code, 429)
        self.assertEqual(bloqueado.json()['segundos'], 30)
        self.assertEqual(self.validar('0482', self.caja.pk).status_code, 429)
        self.assertEqual(self.validar('0482', self.caja.pk + 1).status_code, 403)
        CajaConfigurada.objects.filter(pk=self.caja.pk).update(
            pin_eliminacion_bloqueado_hasta=timezone.now() - timedelta(seconds=1),
        )
        self.assertTrue(self.validar('0482', self.caja.pk).json()['valido'])
        self.assertEqual(self.caja.historial.count(), historial)

    def test_solo_dueno_cambia_pin_y_configuracion_de_caja(self):
        self.client.force_login(self.admin)
        perfil = reverse('accounts:seguridad_pin_pos')
        switch = reverse('cashregister:configuracion_pin', args=[self.caja.pk])
        cajas = reverse('cashregister:configuracion')
        self.assertNotContains(self.client.get(cajas), 'Requerir clave para eliminar producto del carrito')
        self.assertEqual(self.client.get(perfil).status_code, 403)
        self.assertEqual(self.client.post(switch).status_code, 403)
        self.client.force_login(self.dueno)
        self.assertContains(self.client.get(cajas), 'Requerir clave para eliminar producto del carrito')
        self.assertEqual(self.client.post(switch).status_code, 302)
        self.client.force_login(self.operador)
        self.assertTrue(self.validar(None, self.caja.pk).json()['valido'])

    def test_sesion_sin_caja_configurada_tambien_requiere_pin(self):
        self.fijar_pin()
        CashSession.objects.filter(pk=self.sesion.pk).update(caja=None)
        self.client.force_login(self.operador)
        self.assertFalse(self.validar(None, None).json()['valido'])
        self.assertTrue(self.validar('0482', None).json()['valido'])

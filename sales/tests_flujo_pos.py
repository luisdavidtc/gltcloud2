"""Flujo integral del POS: venta mixta → cambio de pago → devolución → nota débito,
con crédito, y verificación de consistencia (inventario, Kardex, caja, cartera).

Ejecutar con: python manage.py test sales.tests_flujo_pos
"""

from decimal import Decimal
from unittest.mock import patch

from django.urls import reverse

from cashregister.denominations import DENOMINACIONES
from cashregister.models import CajaConfigurada, CashMovement, CashSession
from creditos.models import Credito
from company.models import Company, PrintSettings
from inventory import kardex
from inventory.models import MovimientoInventario as M, Product
from inventory.variantes import guardar_variantes
from platform_admin.models import EmpresaModulo, Modulo
from sales import notas
from sales.models import EnvioVenta, HistorialVenta, NotaVenta, Sale
from sales.tests_notas import BaseNotas


class FlujoIntegralPOSTests(BaseNotas):

    def test_controles_del_pos_y_prioridad_del_codigo_de_barras(self):
        pos = reverse('sales:sale_create')
        cotizaciones = reverse('cotizaciones:listado')
        self.assertNotContains(self.client.get(pos), f'href="{cotizaciones}"')
        modulo, _ = Modulo.objects.get_or_create(codigo='cotizaciones', defaults={'nombre': 'Cotizaciones'})
        EmpresaModulo.objects.update_or_create(empresa=self.matriz, modulo=modulo, defaults={'activo': True})
        respuesta = self.client.get(pos)
        self.assertContains(respuesta, f'href="{cotizaciones}"')
        self.assertContains(respuesta, 'id="posEscanearProducto"')
        html = respuesta.content.decode()
        self.assertLess(html.index('id="posDictado"'), html.index('id="clienteBuscar"'))

        self.producto.codigo_barras = '7700000123456'
        self.producto.save(update_fields=['codigo_barras'])
        resultados = self.client.get(reverse('sales:product_search'), {
            'q': self.producto.codigo_barras, 'exacto': '1',
        }).json()['resultados']
        self.assertEqual(resultados[0]['id'], self.producto.pk)
        self.assertEqual(resultados[0]['codigo_barras'], self.producto.codigo_barras)

    def test_pos_identifica_caja_y_rechaza_una_sesion_distinta(self):
        caja = CajaConfigurada.objects.create(empresa=self.matriz, nombre='Caja del mostrador', responsable=self.dueno)
        caja.metodos.add(self.metodos['efectivo'], self.metodos['nequi'])
        CashSession.objects.filter(pk=self.sesion.pk).update(caja=caja)
        url = reverse('sales:sale_create')
        self.assertContains(self.client.get(url), caja.nombre)
        estado = self.client.get(reverse('cashregister:cash_status')).json()
        self.assertEqual(estado['sesion']['caja_nombre'], caja.nombre)

        datos = {
            'origen': 'pos', 'cliente': self.cliente.pk, 'descuento_porcentaje': '0',
            'producto_id': [self.producto.pk], 'cantidad': [2], 'precio_unitario': ['2000'],
            'descuento_item': ['0'], 'pago_metodo': [self.metodos['efectivo'].pk, self.metodos['nequi'].pk],
            'pago_valor': ['1500', '2500'], 'sesion_caja_pos': str(self.sesion.pk + 1),
        }
        self.assertRedirects(self.client.post(url, datos), url, fetch_redirect_response=False)
        self.assertFalse(Sale.objects.filter(empresa=self.matriz).exists())
        datos['sesion_caja_pos'] = str(self.sesion.pk)
        self.assertEqual(self.client.post(url, datos).status_code, 302)
        venta = Sale.objects.get(empresa=self.matriz)
        self.assertEqual(venta.sesion_caja_id, self.sesion.pk)
        self.assertEqual(venta.monto_pagado_con('efectivo'), Decimal('1500'))
        self.assertEqual(venta.monto_pagado_con('nequi'), Decimal('2500'))
        self.assertEqual(CashMovement.objects.get(venta_relacionada=venta).valor, Decimal('1500'))

    @patch('sales.views_acciones.documentos.pdf_factura', return_value=b'%PDF-1.4')
    @patch('sales.views_acciones.enviar_gmail', return_value=True)
    @patch('sales.views_acciones.gmail_seleccionado', return_value=True)
    def test_pos_envia_factura_marcada_despues_de_confirmar(self, seleccionar, gmail, pdf):
        self.cliente.email = 'cliente@example.com'
        self.cliente.save(update_fields=['email'])
        url = reverse('sales:sale_create')
        datos = {
            'origen': 'pos', 'cliente': self.cliente.pk, 'descuento_porcentaje': '0',
            'enviar_factura_correo': '1', 'producto_id': [self.producto.pk],
            'cantidad': [2], 'precio_unitario': ['2000'], 'descuento_item': ['0'],
            'pago_metodo': [self.metodos['efectivo'].pk], 'pago_valor': ['4000'],
        }
        with self.captureOnCommitCallbacks(execute=True):
            respuesta = self.client.post(url, datos)
            self.assertRedirects(respuesta, url, fetch_redirect_response=False)
            gmail.assert_not_called()

        envio = EnvioVenta.objects.get()
        self.assertEqual(envio.estado, EnvioVenta.Estado.ENVIADO)
        self.assertEqual(envio.destinatario, self.cliente.email)
        mensaje = gmail.call_args.args[0]
        self.assertEqual(mensaje.to, [self.cliente.email])
        self.assertEqual(mensaje.attachments[0][2], 'application/pdf')

    def test_resumen_pos_y_arqueo_concilian_ventas_de_la_sesion(self):
        modulo, _ = Modulo.objects.get_or_create(codigo='caja', defaults={'nombre': 'Caja'})
        EmpresaModulo.objects.update_or_create(empresa=self.matriz, modulo=modulo, defaults={'activo': True})
        caja = CajaConfigurada.objects.create(empresa=self.matriz, nombre='Caja POS', responsable=self.dueno)
        banco = self.company.metodos_pago.create(nombre='Bancolombia')
        addi = self.company.metodos_pago.create(nombre='Addi')
        datafono = self.company.metodos_pago.create(nombre='Datáfono')
        caja.metodos.add(self.efectivo, banco, addi, datafono)
        CashSession.objects.filter(pk=self.sesion.pk).update(caja=caja)
        pos = reverse('sales:sale_create')
        arqueo_url = reverse('cashregister:arqueo_pos', args=[self.sesion.pk])
        resumen_url = reverse('cashregister:resumen_pos', args=[self.sesion.pk])
        respuesta = self.client.get(pos)
        self.assertContains(respuesta, resumen_url)
        self.assertContains(respuesta, 'pos-caja-registradora.png')
        self.assertContains(respuesta, 'id="posModoArqueo"')
        self.assertContains(respuesta, 'name="cantidad_100000"')
        self.assertNotContains(respuesta, 'data-pago-rapido')
        self.assertNotContains(respuesta, arqueo_url)
        self.assertEqual(self.client.get(resumen_url).json(), {'efectivo': '0.00', 'transferencias': '0.00', 'datafono_bold': '0.00'})
        datos_venta = {
            'origen': 'pos', 'cliente': self.cliente.pk, 'descuento_porcentaje': '0',
            'producto_id': [self.producto.pk], 'cantidad': ['1'], 'precio_unitario': ['2000'],
            'descuento_item': ['0'], 'pago_metodo': [self.efectivo.pk, banco.pk],
            'pago_valor': ['1000', '1000'], 'efectivo_recibido': '2000', 'sesion_caja_pos': str(self.sesion.pk),
        }
        venta = self.client.post(pos, datos_venta)
        self.assertEqual(venta.status_code, 302)
        venta = self.client.post(pos, {
            **datos_venta, 'pago_metodo': [addi.pk, datafono.pk], 'pago_valor': ['500', '1500'],
            'efectivo_recibido': '',
        })
        self.assertEqual(venta.status_code, 302)
        self.assertEqual(self.client.get(resumen_url).json(), {'efectivo': '1000.00', 'transferencias': '1000.00', 'datafono_bold': '1500.00'})
        self.assertEqual(self.client.get(reverse('cashregister:resumen_pos', args=[self.sesion.pk + 1])).status_code, 409)
        resumen = self.client.get(resumen_url, {'detalle': '1'}).json()
        medios = {fila['nombre']: fila['total'] for fila in resumen['metodos']}
        self.assertEqual(medios[datafono.nombre], '1500.00')
        self.assertEqual(medios[addi.nombre], '500.00')
        self.assertIn('efectivo_esperado', resumen)
        respuesta = self.client.get(arqueo_url)
        self.assertContains(respuesta, 'Datáfono')
        self.assertEqual({metodo.pk: total for metodo, _, total in respuesta.context['filas']}, {
            banco.pk: Decimal('1000'), addi.pk: Decimal('500'), datafono.pk: Decimal('1500'),
        })
        datos = {f'cantidad_{d}': int(d == 1000) for d in DENOMINACIONES}
        datos.update({f'recibido_{banco.pk}': '950.50', f'recibido_{addi.pk}': '0', f'recibido_{datafono.pk}': '0'})
        invalido = self.client.post(arqueo_url, {**datos, f'recibido_{addi.pk}': '-1'})
        self.assertEqual(invalido.status_code, 422)
        self.assertFalse(self.sesion.arqueos_parciales.exists())
        self.assertEqual(self.client.post(arqueo_url, datos).json(), {'ok': True})
        registro = self.sesion.arqueos_parciales.get()
        self.assertEqual(registro.contado, Decimal('1000'))
        self.assertEqual(registro.esperado, Decimal('1000'))
        pago_banco = next(pago for pago in registro.pagos_registrados if pago['metodo_id'] == banco.pk)
        self.assertEqual(pago_banco['diferencia'], '-49.50')
        self.assertEqual(CashMovement.objects.filter(sesion=self.sesion).count(), 1)

    def test_venta_de_servicio_sin_stock_y_nota_credito_sin_reingreso(self):
        self.producto.inventariable = False
        self.producto.save(update_fields=['inventariable'])
        pe = self.pe()
        pe.stock = 0
        pe.save(update_fields=['stock'])
        respuesta = self.client.post(reverse('sales:sale_create'), {
            'origen': 'pos', 'cliente': self.cliente.pk, 'descuento_porcentaje': '0',
            'producto_id': [self.producto.pk], 'cantidad': [2], 'precio_unitario': ['2000'],
            'descuento_item': ['0'], 'pago_metodo': [self.metodos['efectivo'].pk],
            'pago_valor': ['4000'],
        })
        self.assertEqual(respuesta.status_code, 302)
        venta = Sale.objects.get()
        self.assertFalse(venta.items.get().movio_inventario)
        self.assertEqual(self.pe().stock, 0)
        nota = notas.crear_nota_credito(venta, self.dueno, {venta.items.get().pk: 1}, 'devolucion',
                                        'Servicio no prestado', metodo=self.metodos['efectivo'])
        self.assertFalse(nota.reingresa_stock)
        self.assertEqual(self.pe().stock, 0)

    def test_ticket_termico_usa_importes_de_venta_y_pagos_guardados(self):
        empresa = Company.para_empresa(self.matriz)
        PrintSettings.objects.update_or_create(company=empresa, defaults={
            'tamano_ticket': '58mm', 'fuente_ticket': 8, 'margenes': '2,3,4,5',
            'auto_imprimir_pos': True, 'condiciones_garantia_venta': 'Conserva este comprobante.',
        })
        self.producto.atributos_variante = {'color': 'Negro', 'talla': 'M'}
        self.producto.save(update_fields=['atributos_variante'])
        url_pos = reverse('sales:sale_create')
        respuesta = self.client.post(url_pos, {
            'origen': 'pos', 'cliente': self.cliente.pk, 'descuento_porcentaje': '0',
            'producto_id': [self.producto.pk], 'cantidad': [4], 'precio_unitario': ['2000'], 'descuento_item': ['0'],
            'pago_metodo': [self.metodos['efectivo'].pk, self.metodos['nequi'].pk],
            'pago_valor': ['3000', '5000'], 'efectivo_recibido': '10000',
        }, follow=True)
        self.assertContains(respuesta, 'formato=ticket&amp;imprimir=1')
        self.assertNotContains(self.client.get(url_pos), 'formato=ticket&amp;imprimir=1')
        venta = Sale.objects.get()
        efectivo = venta.pagos.get(metodo_pago__codigo='efectivo')
        self.assertEqual(efectivo.valor, Decimal('3000'))
        self.assertEqual(efectivo.efectivo_recibido, Decimal('10000'))
        self.assertEqual(efectivo.cambio_entregado, Decimal('7000'))
        url = reverse('sales:sale_print', args=[venta.pk])
        ticket = self.client.get(url, {'formato': 'ticket'})
        for texto in ('ticket-pos--58', 'FORMA DE PAGO', 'Efectivo recibido', 'Cambio entregado',
                      'Color Negro', 'Talla M', 'Conserva este comprobante.', '--ticket-fuente: 8pt',
                      '--ticket-margen: 2mm 5mm 3mm 4mm'):
            self.assertContains(ticket, texto)
        self.assertEqual(ticket.context['total_pagado_ticket'], venta.total)
        self.assertEqual(ticket['X-Frame-Options'], 'SAMEORIGIN')
        self.assertNotContains(self.client.get(url, {'formato': '80mm'}), 'ticket-pos--58')
        self.assertContains(self.client.get(url, {'formato': 'carta'}), 'invoice-factura')
        empresa.representante_legal = 'Representante de prueba'
        empresa.save(update_fields=['representante_legal'])
        ticket80 = self.client.get(url, {'formato': '80mm'})
        for texto in ('ticket-pos--80', 'ticket_80mm.css', 'DATOS DEL VENDEDOR',
                      'Representante de prueba', 'ticket-pos__tienda', 'Documento generado por el sistema'):
            self.assertContains(ticket80, texto)
        self.assertNotContains(ticket, 'ticket_80mm.css')
        branding = empresa.identidad_visual
        branding.logo_impresion = 'branding/logo-prueba.png'
        branding.save(update_fields=['logo_impresion'])
        con_logo = self.client.get(url, {'formato': '80mm'})
        self.assertContains(con_logo, 'branding/logo-prueba.png')
        self.assertNotContains(con_logo, 'ticket-pos__tienda')

    def test_pos_descuenta_solo_la_variante_vendida(self):
        guardar_variantes(self.producto, self.matriz, [{
            'pk': None, 'atributos': {'color': 'Negro'}, 'codigo': 'NEGRO-001',
            'barras': '9901234', 'precio': Decimal('2000'), 'costo': Decimal('1000'),
            'stock': Decimal('5'), 'unidad': 'UND', 'activo': True, 'visible': False,
        }], self.dueno)
        variante = Product.objects.get(producto_base=self.producto, codigo='NEGRO-001')
        datos = self.client.get(reverse('sales:product_search'), {'q': '9901234'}).json()
        self.assertEqual([p['id'] for p in datos['resultados']], [variante.pk])
        respuesta = self.client.post(reverse('sales:sale_create'), {
            'origen': 'pos', 'cliente': self.cliente.pk, 'descuento_porcentaje': '0',
            'producto_id': [variante.pk], 'cantidad': [2], 'precio_unitario': ['2000'],
            'descuento_item': ['0'], 'pago_metodo': [self.metodos['efectivo'].pk],
            'pago_valor': ['4000'],
        })
        self.assertEqual(respuesta.status_code, 302)
        self.assertEqual(Sale.objects.get().items.get().producto_id, variante.pk)
        self.assertEqual(variante.disponibilidad_en(self.matriz).stock, 3)
        self.assertEqual(self.pe().stock, 10)

    def test_venta_mixta_cambio_de_pago_devolucion_y_nota_debito(self):
        # 1) venta mixta: efectivo + Nequi
        total_aprox = 4 * 2000
        r = self.client.post(reverse('sales:sale_create'), {
            'origen': 'pos', 'cliente': self.cliente.pk, 'descuento_porcentaje': '0',
            'producto_id': [self.producto.pk], 'cantidad': [4], 'precio_unitario': ['2000'], 'descuento_item': ['0'],
            'pago_metodo': [self.metodos['efectivo'].pk, self.metodos['nequi'].pk], 'pago_valor': ['3000', str(total_aprox - 3000)]})
        self.assertEqual(r.status_code, 302)
        venta = Sale.objects.get()
        self.assertEqual(venta.metodo_pago, Sale.MetodoPago.MIXTO)
        self.assertEqual(self.pe().stock, 6)

        # 2) cambio de forma de pago (misma caja abierta): todo a transferencia
        r = self.client.post(reverse('sales:sale_cambiar_pago', args=[venta.pk]), {
            'pago_metodo': [self.metodos['nequi'].pk], 'pago_valor': [str(venta.total)], 'motivo': 'El cliente pagó todo por Nequi', 'confirmar': 'on'})
        self.assertEqual(r.status_code, 302)
        efectivo_neto = (sum(m.valor for m in CashMovement.objects.filter(venta_relacionada=venta, tipo='ingreso'))
                         - sum(m.valor for m in CashMovement.objects.filter(venta_relacionada=venta, tipo='ajuste_negativo')))
        self.assertEqual(efectivo_neto, 0)

        # 3) devolución parcial de 1 unidad reembolsada por la caja
        item = venta.items.get()
        nota = notas.crear_nota_credito(venta, self.dueno, {item.pk: 1}, 'devolucion', 'Producto defectuoso', metodo=self.metodos['efectivo'])
        self.assertEqual(self.pe().stock, 7)

        # 4) nota débito de contado
        nd = notas.crear_nota_debito(venta, self.dueno, Decimal('500'), 'ajuste_precio', 'Ajuste acordado', metodo=self.metodos['efectivo'])

        # Consistencia global
        self.assertEqual([n.numero for n in NotaVenta.objects.order_by('id')], [nota.numero, nd.numero])
        self.assertEqual(list(HistorialVenta.objects.filter(venta=venta).order_by('id').values_list('accion', flat=True)),
                         ['cambio_pago', 'nota_credito', 'nota_debito'])
        c = kardex.conciliacion(self.matriz, self.producto)             # Kardex = inventario real, sin regularizar nada
        self.assertTrue(c['cuadrado'], c)
        self.assertEqual((c['unidades_kardex'], c['unidades_real']), (7, 7))
        self.assertEqual(M.objects.filter(documento=venta.numero, origen='venta').count(), 1)       # sin duplicados
        self.assertEqual(M.objects.filter(origen='nota_credito').count(), 1)
        for pantalla in (reverse('sales:sale_detail', args=[venta.pk]), reverse('sales:sale_historial', args=[venta.pk]),
                         reverse('sales:sale_pdf', args=[venta.pk]), reverse('inventory:kardex') + f'?producto={self.producto.pk}'):
            self.assertEqual(self.client.get(pantalla).status_code, 200, pantalla)

    def test_credito_nota_credito_abono_y_listado(self):
        venta = self.vender_credito(4, abono=2000)
        c = Credito.objects.get(venta=venta)
        nota = self.nc(venta, 1, metodo=None)
        c.refresh_from_db()
        self.assertEqual(c.saldo_pendiente, venta.total - 2000 - nota.valor)
        r = self.client.post(reverse('creditos:credito_abonar', args=[c.pk]), {
            'metodo_pago': self.metodos['efectivo'].pk, 'valor': str(c.saldo_pendiente), 'referencia': 'f1'})
        self.assertEqual(r.status_code, 302)
        c.refresh_from_db()
        self.assertEqual((c.saldo_pendiente, c.estado), (Decimal('0'), 'pagado'))
        self.assertEqual(self.cliente.para_empresa(self.matriz).saldo_utilizado, Decimal('0'))
        self.assertEqual(self.client.get(reverse('creditos:credito_list')).status_code, 200)


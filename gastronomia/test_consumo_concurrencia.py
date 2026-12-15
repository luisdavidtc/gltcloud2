from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from decimal import Decimal
from threading import Barrier
from unittest import skipUnless
from unittest.mock import patch
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.db import close_old_connections, connection
from django.test import Client as ClienteWeb, TransactionTestCase
from django.urls import reverse

from cashregister.denominations import DENOMINACIONES
from cashregister.models import CashSession
from clients.models import Client
from company.models import Company
from inventory.models import Category, Product
from platform_admin.models import EmpresaModulo, Modulo
from sales.models import Sale
from tenants.models import Empresa

from .models import ConfiguracionConsumo, ConsumoRecetaPOS, DescuentoPorReceta, PoliticaStockReceta
from .recetas import publicar_receta


@skipUnless(connection.vendor == 'postgresql', 'La prueba de bloqueo simultáneo necesita PostgreSQL.')
class ConsumoConcurrenteTests(TransactionTestCase):
    @patch('django.utils.timezone.now', return_value=datetime(2026, 7, 14, 15, tzinfo=timezone.utc))
    def test_dos_ventas_con_un_solo_plato_disponible(self, ahora):
        empresa = Empresa.objects.create(nombre_comercial='Restaurante concurrente', nit='991000020', estado='activa')
        for codigo in ('ventas', 'inventario', 'caja', 'clientes', 'gastronomia'):
            modulo, _ = Modulo.objects.get_or_create(codigo=codigo, defaults={'nombre': codigo})
            EmpresaModulo.objects.get_or_create(empresa=empresa, modulo=modulo)
        usuario = get_user_model().objects.create_user('admin-gastro', role='admin', empresa=empresa)
        CashSession.objects.create(
            empresa=empresa, usuario=usuario, saldo_inicial=0,
            apertura_denominaciones={str(denominacion): 0 for denominacion in DENOMINACIONES},
        )
        cliente = Client.objects.create(empresa=empresa, nombre='Consumidor', documento='200')
        metodo = Company.para_empresa(empresa).metodos_pago.create(nombre='Efectivo', codigo='efectivo', afecta_caja=True)
        categoria = Category.objects.create(empresa=empresa, nombre='Comidas')
        materia = Product.objects.create(empresa=empresa, codigo='M-1', nombre='Materia', categoria=categoria)
        stock = materia.para_empresa(empresa)
        stock.stock = 1
        stock.save(update_fields=['stock'])
        elaborado = Product.objects.create(empresa=empresa, codigo='P-1', nombre='Plato', categoria=categoria,
                                           inventariable=False)
        ficha = elaborado.para_empresa(empresa)
        publicar_receta(empresa, usuario, ficha.pk, [
            {'ingrediente': stock, 'cantidad': Decimal(1), 'unidad': materia.unidad_medida},
        ], porciones=1, minutos=0, instrucciones='')
        DescuentoPorReceta.objects.create(producto_empresa=ficha)
        ConfiguracionConsumo.objects.create(empresa=empresa, politica=PoliticaStockReceta.BLOQUEAR)

        barrera = Barrier(2, timeout=15)

        def vender():
            close_old_connections()
            try:
                web = ClienteWeb()
                web.force_login(usuario)
                barrera.wait()
                web.post(reverse('sales:sale_create'), {
                    'origen': 'pos', 'cliente': cliente.pk, 'descuento_porcentaje': '0',
                    'producto_id': [elaborado.pk], 'cantidad': ['1'], 'precio_unitario': ['6000'],
                    'descuento_item': ['0'], 'pago_metodo': [metodo.pk], 'pago_valor': ['6000'],
                    'token_receta_pos': uuid4().hex,
                })
            finally:
                close_old_connections()

        with ThreadPoolExecutor(max_workers=2) as pool:
            tareas = [pool.submit(vender) for _ in range(2)]
            for tarea in tareas:
                tarea.result(timeout=25)
        stock.refresh_from_db()
        self.assertEqual(stock.stock, 0)
        self.assertEqual(Sale.objects.filter(empresa=empresa).count(), 1)
        self.assertEqual(ConsumoRecetaPOS.objects.filter(item__venta__empresa=empresa).count(), 1)

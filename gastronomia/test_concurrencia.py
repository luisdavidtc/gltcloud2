from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from threading import Barrier

from django.contrib.auth import get_user_model
from django.db import close_old_connections, connection
from django.test import TransactionTestCase

from inventory.models import Category, Product
from tenants.models import Empresa

from .models import VersionReceta
from .recetas import publicar_receta


class VersionesConcurrentesTests(TransactionTestCase):
    def test_publicar_dos_versiones_concurrentes_en_postgresql(self):
        if connection.vendor != 'postgresql':
            self.skipTest('Este caso requiere los bloqueos de filas de PostgreSQL.')

        empresa = Empresa.objects.create(nombre_comercial='Cocina de prueba', nit='999-8')
        autor = get_user_model().objects.create_user(username='chef-test', password='prueba', empresa=empresa)
        categoria, _ = Category.obtener_o_crear(empresa, 'Cocina')
        plato = Product.objects.create(empresa=empresa, categoria=categoria, codigo='P', nombre='Plato')
        insumo = Product.objects.create(empresa=empresa, categoria=categoria, codigo='I', nombre='Insumo',
                                        unidad_medida='KG')
        pe = plato.para_empresa(empresa)
        ingrediente = insumo.para_empresa(empresa)
        listo = Barrier(2)

        def publicar():
            close_old_connections()
            try:
                listo.wait(timeout=10)
                return publicar_receta(
                    empresa, autor, pe.pk, [{'ingrediente': ingrediente, 'cantidad': Decimal('250'), 'unidad': 'GR'}],
                    porciones=1, minutos=0, instrucciones='',
                ).numero
            finally:
                close_old_connections()

        with ThreadPoolExecutor(max_workers=2) as procesos:
            resultados = [procesos.submit(publicar) for _ in range(2)]
            self.assertEqual(sorted(f.result(timeout=25) for f in resultados), [1, 2])
        self.assertEqual(VersionReceta.objects.filter(producto_empresa=pe).count(), 2)

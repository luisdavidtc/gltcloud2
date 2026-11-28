import unittest
from decimal import Decimal
from .calculos import calcular
class CalculosTests(unittest.TestCase):
    def test_iva_incluido(self):
        r=calcular([(1,Decimal('119000'),Decimal('19'))],Decimal('0'))
        self.assertEqual(r['total'],Decimal('119000.00'))
        self.assertEqual(r['iva'],Decimal('19000.00'))
    def test_exento(self):
        self.assertEqual(calcular([(2,Decimal('5000'),Decimal('0'))],0)['iva'],0)
    def test_descuento(self):
        r=calcular([(1,Decimal('119000'),Decimal('19'))],10)
        self.assertEqual(r['total'],Decimal('107100.00'))
        self.assertEqual(r['iva'],Decimal('17100.00'))
    def test_rango(self):
        with self.assertRaises(ValueError): calcular([],101)
    def test_nan(self):
        with self.assertRaises(ValueError): calcular([(1,Decimal('NaN'),19)],0)

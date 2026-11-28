"""
test_cufe.py
============

Pruebas unitarias de `cufe.generar_cufe`. No dependen de Django ni de
ninguna base de datos — se pueden correr con:

    python -m pytest test_cufe.py -v

o, sin pytest instalado, directamente con unittest:

    python -m unittest test_cufe.py -v
"""

import re
import unittest
from decimal import Decimal

from accounting.cufe import AMBIENTE_PRODUCCION, AMBIENTE_PRUEBAS, ImpuestoCUFE, generar_cufe

# Datos ficticios de Habilitación/Sandbox — ningún dato aquí
# corresponde a un NIT, factura o clave técnica reales.
DATOS_DUMMY = dict(
    num_fac='SETP990000001',
    fec_fac='2026-09-23',
    hor_fac='14:30:00-05:00',
    val_fac=Decimal('100000.00'),
    nit_ofe='900123456',
    num_adq='222222222222',
    clave_tecnica='fc8eac422eba16e22ffd8c6f94b3f40a6e38162c',
    val_tot=Decimal('119000.00'),
    tipo_ambiente=AMBIENTE_PRUEBAS,
    impuestos=[ImpuestoCUFE(codigo='01', valor=Decimal('19000.00'))],
)

PATRON_HEX_96 = re.compile(r'^[0-9a-f]{96}$')


class GenerarCUFETests(unittest.TestCase):

    def test_longitud_y_formato_hexadecimal(self):
        """El CUFE siempre debe ser una cadena de 96 caracteres
        hexadecimales en minúscula (SHA-384 = 384 bits = 96 nibbles)."""
        cufe = generar_cufe(**DATOS_DUMMY)
        self.assertEqual(len(cufe), 96)
        self.assertTrue(
            PATRON_HEX_96.match(cufe),
            f'El CUFE contiene caracteres fuera de 0-9a-f: {cufe}',
        )

    def test_es_determinista(self):
        """Los mismos datos de entrada SIEMPRE deben producir el mismo
        CUFE — si no fuera así, la DIAN nunca podría validar la
        factura recalculando el hash con los datos del XML recibido."""
        cufe_1 = generar_cufe(**DATOS_DUMMY)
        cufe_2 = generar_cufe(**DATOS_DUMMY)
        self.assertEqual(cufe_1, cufe_2)

    def test_cambiar_un_solo_campo_cambia_el_hash(self):
        """Cambiar cualquier campo de entrada (aunque sea un solo
        centavo del total) debe producir un CUFE completamente
        distinto — es la propiedad de avalancha esperada de un hash
        criptográfico, y la base de que el CUFE detecte adulteración."""
        cufe_original = generar_cufe(**DATOS_DUMMY)

        datos_modificados = dict(DATOS_DUMMY)
        datos_modificados['val_tot'] = Decimal('119000.01')
        cufe_modificado = generar_cufe(**datos_modificados)

        self.assertNotEqual(cufe_original, cufe_modificado)

    def test_funciona_en_ambiente_de_produccion(self):
        """El único cambio entre ambientes es el dígito final
        (TipoAmbiente); la función debe aceptar ambos sin error."""
        datos_produccion = dict(DATOS_DUMMY, tipo_ambiente=AMBIENTE_PRODUCCION)
        cufe_produccion = generar_cufe(**datos_produccion)
        cufe_pruebas = generar_cufe(**DATOS_DUMMY)

        self.assertEqual(len(cufe_produccion), 96)
        self.assertNotEqual(
            cufe_produccion, cufe_pruebas,
            'Un CUFE de producción y uno de pruebas con los mismos '
            'demás datos nunca deben coincidir.',
        )

    def test_completa_impuestos_faltantes_con_ceros(self):
        """Si se pasa 1 solo impuesto (o ninguno), las posiciones
        CodImp2/ValImp2 y CodImp3/ValImp3 deben completarse en cero —
        nunca omitirse — porque la cadena del CUFE tiene un largo fijo
        de posiciones esperado por la DIAN."""
        datos_sin_impuestos = dict(DATOS_DUMMY, impuestos=[])
        cufe_sin_impuestos = generar_cufe(**datos_sin_impuestos)

        datos_un_impuesto = dict(DATOS_DUMMY, impuestos=[ImpuestoCUFE('01', Decimal('19000.00'))])
        cufe_un_impuesto = generar_cufe(**datos_un_impuesto)

        # Ambos deben ser hashes válidos de 96 caracteres, y distintos
        # entre sí (0 impuestos vs. 1 impuesto son cadenas distintas).
        self.assertEqual(len(cufe_sin_impuestos), 96)
        self.assertEqual(len(cufe_un_impuesto), 96)
        self.assertNotEqual(cufe_sin_impuestos, cufe_un_impuesto)

    def test_mas_de_3_impuestos_lanza_error(self):
        """La cadena del CUFE solo tiene 3 posiciones de impuesto — pasar
        una cuarta debe fallar explícitamente, nunca truncarse en
        silencio (eso generaría un CUFE que la DIAN rechazaría sin dar
        pista de por qué)."""
        datos_4_impuestos = dict(
            DATOS_DUMMY,
            impuestos=[
                ImpuestoCUFE('01', Decimal('19000.00')),
                ImpuestoCUFE('02', Decimal('5000.00')),
                ImpuestoCUFE('03', Decimal('1000.00')),
                ImpuestoCUFE('04', Decimal('500.00')),
            ],
        )
        with self.assertRaises(ValueError):
            generar_cufe(**datos_4_impuestos)

    def test_campo_obligatorio_vacio_lanza_error(self):
        """Un NIT (u otro campo obligatorio) vacío debe rechazarse de
        inmediato en vez de generar un CUFE con un hueco en la cadena,
        que sería indistinguible de un error silencioso."""
        datos_sin_nit = dict(DATOS_DUMMY, nit_ofe='')
        with self.assertRaises(ValueError):
            generar_cufe(**datos_sin_nit)

    def test_acepta_valores_como_float_o_string_numerico(self):
        """`val_fac`/`val_tot`/el valor de cada impuesto deben aceptar
        `float` o `str` numérico además de `Decimal` — conveniente
        cuando el dato llega ya serializado (ej. de un formulario o de
        un JSON), siempre que el resultado sea reproducible."""
        datos_float = dict(DATOS_DUMMY)
        datos_float['val_fac'] = 100000.00
        datos_float['val_tot'] = '119000.00'
        cufe_float = generar_cufe(**datos_float)

        cufe_decimal = generar_cufe(**DATOS_DUMMY)
        self.assertEqual(cufe_float, cufe_decimal)


if __name__ == '__main__':
    unittest.main()

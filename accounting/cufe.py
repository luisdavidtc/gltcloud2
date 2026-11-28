"""
cufe.py
=======

Generador del CUFE (Código Único de Facturación Electrónica) para
Colombia, según el Anexo Técnico de Factura Electrónica de Venta
vigente de la DIAN (Resolución 000042 de 2020, numeral "Generación
del CUFE").

El CUFE es un hash SHA-384 (96 caracteres hexadecimales) calculado
sobre una cadena de texto plano formada por la concatenación, EN UN
ORDEN EXACTO, de los siguientes campos de la factura:

    NumFac + FecFac + HorFac + ValFac
    + CodImp1 + ValImp1
    + CodImp2 + ValImp2
    + CodImp3 + ValImp3
    + ValTot + NitOFE + NumAdq + ClaveTecnica + TipoAmbiente

Cualquier alteración de uno solo de estos campos (o de su formato)
produce un hash completamente distinto — por eso el formateo de cada
campo (fechas, horas, decimales) debe ser EXACTO y consistente con lo
que se reportó en el XML de la factura enviado a la DIAN.

Este módulo no depende de Django ni de ningún modelo del ERP: es una
función pura (`generar_cufe`) que recibe valores ya resueltos y
devuelve el hash. La integración con los modelos de facturación
(tomar el NIT, los impuestos y el consecutivo desde `Sale`/`Company`,
por ejemplo) se hace en la capa de servicios del proyecto, no aquí —
así esta función se puede probar de forma aislada y reutilizar igual
en cualquier otro contexto (un comando de management, una tarea
asíncrona, etc.).
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP


# ---------------------------------------------------------------------
# Tipo de ambiente DIAN (numeral 3 del Anexo Técnico, catálogo
# "TipoAmbiente" del documento UBL): 1 = Producción, 2 = Pruebas
# (Habilitación/Sandbox). Se usa tal cual como texto, sin ceros a la
# izquierda ni comillas.
# ---------------------------------------------------------------------
AMBIENTE_PRODUCCION = '1'
AMBIENTE_PRUEBAS = '2'


def _formatear_valor_monetario(valor) -> str:
    """Formatea un valor monetario/impuesto con exactamente 2 decimales
    y punto como separador decimal (nunca coma, nunca separador de
    miles) — es el formato que exige la cadena del CUFE para
    ValFac/ValImp/ValTot.

    Acepta `Decimal`, `float`, `int` o `str` numérico. Se convierte
    siempre a través de `Decimal` (nunca `float` directo) para evitar
    errores de redondeo binario que cambiarían el hash resultante.

    Un valor `None` o vacío (impuesto que no aplica, ej. `CodImp2`
    sin usar) se formatea como '0.00' — nunca se omite el campo, el
    Anexo Técnico exige la posición aunque el valor sea cero.
    """
    if valor is None or valor == '':
        valor = Decimal('0')
    decimal_valor = Decimal(str(valor)).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
    return f'{decimal_valor:.2f}'


@dataclass
class ImpuestoCUFE:
    """Un impuesto discriminado de la factura (IVA, INC/Consumo, ICA...).

    `codigo` es el código DIAN del tipo de impuesto (catálogo del
    Anexo Técnico, ej. '01' = IVA, '02' = Impuesto al Consumo,
    '03' = ICA, '04' = ReteIVA, etc. — usar el que corresponda a tu
    resolución de facturación). `valor` es el valor total de ESE
    impuesto en la factura (no la tarifa/porcentaje).
    """
    codigo: str
    valor: Decimal


def generar_cufe(
    num_fac: str,
    fec_fac: str,
    hor_fac: str,
    val_fac,
    nit_ofe: str,
    num_adq: str,
    clave_tecnica: str,
    val_tot,
    tipo_ambiente: str = AMBIENTE_PRUEBAS,
    impuestos: list[ImpuestoCUFE] | None = None,
) -> str:
    """Genera el CUFE de una factura electrónica.

    Parámetros
    ----------
    num_fac : str
        Número/consecutivo de la factura, EXACTAMENTE como aparece en
        el campo `cbc:ID` del XML UBL (ej. "SETP990000001").
    fec_fac : str
        Fecha de la factura en formato `YYYY-MM-DD` (ej. "2026-09-23").
        Debe ser la misma fecha que `cbc:IssueDate` del XML.
    hor_fac : str
        Hora de la factura en formato `HH:MM:SS-05:00` (ej.
        "14:30:00-05:00" — Colombia siempre usa el offset -05:00,
        sin importar horario de verano, porque no lo observa). Debe
        coincidir con `cbc:IssueTime` del XML.
    val_fac : Decimal | float | int | str
        Valor base de la factura ANTES de impuestos (subtotal).
    nit_ofe : str
        NIT del Obligado a Facturar Electrónicamente (el emisor),
        SIN dígito de verificación y sin puntos/guiones — solo dígitos.
    num_adq : str
        Número de documento del adquirente (NIT o cédula del
        cliente). Para consumidor final sin identificación, usar el
        valor que tu resolución de facturación defina (habitualmente
        "222222222222").
    clave_tecnica : str
        Clave técnica asignada por la DIAN al habilitar el software
        facturador (se obtiene una sola vez en el proceso de
        habilitación; es distinta para ambiente de pruebas y de
        producción).
    val_tot : Decimal | float | int | str
        Valor TOTAL de la factura (con impuestos incluidos) —
        `cbc:PayableAmount` del XML.
    tipo_ambiente : str
        '1' = Producción, '2' = Pruebas/Habilitación (constantes
        `AMBIENTE_PRODUCCION`/`AMBIENTE_PRUEBAS` de este módulo).
        Por defecto queda en Pruebas para no arriesgar generar un
        CUFE de producción por accidente durante el desarrollo.
    impuestos : list[ImpuestoCUFE], opcional
        Hasta 3 impuestos discriminados (CodImp1/ValImp1,
        CodImp2/ValImp2, CodImp3/ValImp3). Si se pasan menos de 3, los
        restantes se completan con código y valor en cero — el Anexo
        Técnico exige que las 3 posiciones existan en la cadena
        aunque una factura solo tenga IVA. Si se pasan más de 3 se
        lanza `ValueError` (la cadena del CUFE no tiene una cuarta
        posición de impuesto).

    Devuelve
    -------
    str
        El CUFE: 96 caracteres hexadecimales en minúscula (dígest
        SHA-384 de la cadena construida, codificada en UTF-8).

    Lanza
    -----
    ValueError
        Si se reciben más de 3 impuestos, o si algún campo obligatorio
        viene vacío (evita silenciosamente generar un CUFE inválido
        por un dato faltante).
    """
    campos_obligatorios = {
        'num_fac': num_fac, 'fec_fac': fec_fac, 'hor_fac': hor_fac,
        'nit_ofe': nit_ofe, 'num_adq': num_adq, 'clave_tecnica': clave_tecnica,
        'tipo_ambiente': tipo_ambiente,
    }
    faltantes = [nombre for nombre, valor in campos_obligatorios.items() if not valor]
    if faltantes:
        raise ValueError(f'Faltan campos obligatorios para el CUFE: {", ".join(faltantes)}')

    impuestos = list(impuestos or [])
    if len(impuestos) > 3:
        raise ValueError('El CUFE solo admite hasta 3 impuestos discriminados (CodImp1-3/ValImp1-3).')
    # Completa hasta 3 posiciones con código/valor en cero, en el
    # mismo orden en que se recibieron (el orden importa: el primer
    # impuesto de la lista ocupa CodImp1/ValImp1, etc.).
    while len(impuestos) < 3:
        impuestos.append(ImpuestoCUFE(codigo='00', valor=Decimal('0')))

    partes_impuestos = ''.join(
        f'{imp.codigo}{_formatear_valor_monetario(imp.valor)}'
        for imp in impuestos
    )

    cadena = (
        f'{num_fac}'
        f'{fec_fac}'
        f'{hor_fac}'
        f'{_formatear_valor_monetario(val_fac)}'
        f'{partes_impuestos}'
        f'{_formatear_valor_monetario(val_tot)}'
        f'{nit_ofe}'
        f'{num_adq}'
        f'{clave_tecnica}'
        f'{tipo_ambiente}'
    )

    # SHA-384 sobre la cadena codificada en UTF-8 — nunca ASCII/latin-1,
    # para que nombres/documentos con caracteres especiales (si alguna
    # vez entraran, aunque los campos del CUFE son numéricos/alfanuméricos
    # simples) se codifiquen de forma consistente y reproducible.
    digest = hashlib.sha384(cadena.encode('utf-8')).hexdigest()
    return digest


# ---------------------------------------------------------------------
# Ejemplo ejecutable con datos ficticios de Habilitación (ambiente de
# pruebas) — no corresponde a ninguna factura ni NIT real.
# ---------------------------------------------------------------------
if __name__ == '__main__':
    cufe_ejemplo = generar_cufe(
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
    print('CUFE generado (ambiente de pruebas):')
    print(cufe_ejemplo)
    print(f'Longitud: {len(cufe_ejemplo)} caracteres')

"""Intercambio del catálogo contable de una empresa en CSV UTF-8."""

import csv
from io import StringIO

from django.core.exceptions import ValidationError
from django.db import transaction
from django.http import HttpResponse

from . import services
from .models import CuentaContable, NaturalezaCuenta, TipoCuenta

CAMPOS = ('codigo', 'nombre', 'padre', 'naturaleza', 'tipo', 'acepta_movimiento', 'activa', 'descripcion')


def exportar_plan(empresa):
    respuesta = HttpResponse('\ufeff', content_type='text/csv; charset=utf-8')
    respuesta['Content-Disposition'] = 'attachment; filename="plan-de-cuentas.csv"'
    escritor = csv.writer(respuesta)
    escritor.writerow(CAMPOS)
    cuentas = CuentaContable.objects.filter(empresa=empresa).select_related('padre')
    for cuenta in cuentas:
        valores = (cuenta.codigo, cuenta.nombre, cuenta.padre.codigo if cuenta.padre else '',
                   cuenta.naturaleza, cuenta.tipo, int(cuenta.acepta_movimiento), int(cuenta.activa),
                   cuenta.descripcion)
        escritor.writerow([
            "'" + valor if isinstance(valor, str) and valor.startswith(('=', '+', '-', '@', '\t', '\r', '\n'))
            else valor for valor in valores
        ])
    return respuesta


@transaction.atomic
def importar_plan(empresa, usuario, archivo):
    if not archivo or archivo.size > 2_000_000:
        raise ValueError('Selecciona un CSV de hasta 2 MB.')
    try:
        lector = csv.DictReader(StringIO(archivo.read().decode('utf-8-sig')), strict=True)
        if not lector.fieldnames or set(lector.fieldnames) != set(CAMPOS) or len(lector.fieldnames) != len(CAMPOS):
            raise ValueError('El CSV debe usar las columnas de la exportación del plan de cuentas.')
        filas = []
        for numero, fila in enumerate(lector, 2):
            if None in fila or any(valor is None for valor in fila.values()) or numero > 5001:
                raise ValueError(f'Fila {numero}: columnas inválidas o límite de 5.000 cuentas superado.')
            datos = {campo: valor.strip() for campo, valor in fila.items()}
            for campo in ('nombre', 'descripcion'):
                if datos[campo].startswith(("'=", "'+", "'-", "'@")):
                    datos[campo] = datos[campo][1:]
            filas.append((numero, datos))
    except (UnicodeError, csv.Error) as exc:
        raise ValueError('El archivo debe ser un CSV válido en UTF-8.') from exc

    if not filas:
        raise ValueError('El CSV no contiene cuentas.')
    type(empresa).objects.select_for_update().get(pk=empresa.pk)
    existentes = {c.codigo: c for c in CuentaContable.objects.filter(empresa=empresa)}
    iniciales = set(existentes)
    vistos = set()
    for numero, datos in sorted(filas, key=lambda fila: len(fila[1]['codigo'])):
        codigo, padre = datos['codigo'], datos['padre']
        if not codigo or codigo in vistos:
            raise ValueError(f'Fila {numero}: código inválido o repetido.')
        vistos.add(codigo)
        if codigo in existentes:
            continue
        if padre and (padre == codigo or not codigo.startswith(padre) or padre not in existentes):
            raise ValueError(f'Fila {numero}: cuenta padre inválida o inexistente.')
        if (datos['naturaleza'] not in dict(NaturalezaCuenta.choices) or datos['tipo'] not in dict(TipoCuenta.choices)
                or datos['activa'] not in ('0', '1') or datos['acepta_movimiento'] not in ('0', '1')):
            raise ValueError(f'Fila {numero}: naturaleza, tipo o estado inválido.')
        try:
            cuenta = services.crear_cuenta(empresa, usuario, {
                **datos, 'padre': str(existentes[padre].pk) if padre else '',
            })
            existentes[codigo] = cuenta
        except (ValueError, ValidationError) as exc:
            raise ValueError(f'Fila {numero}: {exc}') from exc

    # Crear primero la jerarquía y desactivar las hojas antes de sus padres.
    for numero, datos in sorted(filas, key=lambda fila: -len(fila[1]['codigo'])):
        cuenta = existentes[datos['codigo']]
        if datos['codigo'] not in iniciales and datos['activa'] == '0':
            try:
                services.desactivar_cuenta(cuenta)
            except ValueError as exc:
                raise ValueError(f'Fila {numero}: {exc}') from exc
    return len(vistos - iniciales), len(vistos & iniciales)

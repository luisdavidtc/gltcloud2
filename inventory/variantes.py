"""Referencias de producto. Cada variante usa Product y ProductoEmpresa."""

import json
import re

from django import forms
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils.text import slugify

from . import services
from .cantidades import cantidad_decimal
from .models import Product, ProductoEmpresa, UnidadMedida

CARACTERISTICAS = {
    'color': 'Color', 'talla': 'Talla', 'capacidad': 'Capacidad de almacenamiento',
    'marca': 'Marca', 'modelo': 'Modelo', 'material': 'Material',
    'presentacion': 'Presentación', 'unidad_medida': 'Unidad de medida',
}
MAX_VARIANTES = 80


def valores(producto):
    pe = producto.disponibilidad_en(producto.empresa)
    return {
        'id': producto.pk, 'atributos': producto.atributos_variante, 'codigo': producto.codigo,
        'barras': producto.codigo_barras, 'precio': str(pe.precio_venta), 'costo': str(pe.precio_compra),
        'stock': str(pe.stock), 'activo': pe.activo, 'visible': pe.visible_en_tienda,
        'edicion': producto.pk,
    }


def leer_variantes(raw, empresa, instancia, codigo_base, barras_base, inventariable, unidad_base):
    if raw is None:
        return []
    try:
        filas = json.loads(raw)
    except (ValueError, TypeError, RecursionError) as exc:
        raise ValidationError('Los datos de variantes no son válidos.') from exc
    if not isinstance(filas, list) or len(filas) > MAX_VARIANTES:
        raise ValidationError(f'Se admiten hasta {MAX_VARIANTES} variantes por producto.')
    if filas and instancia.producto_base_id:
        raise ValidationError('Edita las combinaciones desde el producto base.')
    existentes = {
        p.pk: p for p in Product.objects.filter(empresa=empresa, producto_base=instancia)
    } if instancia.pk else {}
    vistos, codigos, combinaciones, resultado = set(), set(), set(), []
    barras_usadas = {(barras_base or '').casefold()}
    dinero = forms.DecimalField(max_digits=12, decimal_places=2, min_value=0)
    for idx, fila in enumerate(filas, 1):
        try:
            if not isinstance(fila, dict):
                raise ValueError('La fila es inválida.')
            pk = fila.get('id')
            if pk is not None and (type(pk) is not int or pk not in existentes or pk in vistos):
                raise ValueError('La referencia no pertenece a este producto.')
            if pk is not None:
                vistos.add(pk)
            atributos = fila.get('atributos')
            if not isinstance(atributos, dict) or not atributos or len(atributos) > 12:
                raise ValueError('Agrega al menos una característica.')
            atributos_limpios = {}
            for k, v in atributos.items():
                if not isinstance(v, str) or not v.strip() or len(v.strip()) > 80:
                    raise ValueError('Cada característica requiere un valor de hasta 80 caracteres.')
                if k not in CARACTERISTICAS and not re.fullmatch(r'personalizada:[\w -]{1,40}', k):
                    raise ValueError('Característica no reconocida.')
                if k.startswith('personalizada:'):
                    nombre = slugify(k.split(':', 1)[1])
                    if any(campo in nombre for campo in ('imei', 'lote', 'serie', 'serial', 'vencimiento')):
                        raise ValueError('Usa características comerciales. IMEI, lotes y series requieren trazabilidad privada.')
                atributos_limpios[k.strip().lower()] = v.strip()
            atributos = atributos_limpios
            huella = tuple(sorted((k, v.casefold()) for k, v in atributos.items()))
            if huella in combinaciones:
                raise ValueError('La combinación se repite.')
            combinaciones.add(huella)
            codigo = forms.CharField(max_length=50).clean(fila.get('codigo')).upper()
            if codigo.casefold() == (codigo_base or '').casefold() or codigo.casefold() in codigos:
                raise ValueError('El SKU está repetido.')
            if Product.objects.filter(empresa=empresa, codigo__iexact=codigo).exclude(pk=pk).exists():
                raise ValueError(f'El SKU {codigo} ya existe.')
            codigos.add(codigo.casefold())
            unidad = atributos.get('unidad_medida', existentes[pk].unidad_medida if pk else unidad_base)
            if unidad not in UnidadMedida.values:
                raise ValueError('Elige una unidad de medida válida.')
            if pk and unidad != existentes[pk].unidad_medida:
                raise ValueError('Cambia la unidad desde la ficha del SKU para validar su historial de stock.')
            barras = forms.CharField(max_length=100, required=False).clean(fila.get('barras'))
            if barras and (
                barras.casefold() in barras_usadas
                or Product.objects.filter(empresa=empresa, codigo_barras__iexact=barras).exclude(pk=pk).exists()
            ):
                raise ValueError('El código de barras ya está en uso.')
            if barras:
                barras_usadas.add(barras.casefold())
            cantidad = cantidad_decimal(fila.get('stock') or 0, unidad)
            if cantidad < 0:
                raise ValueError('El saldo inicial no puede ser negativo.')
            if not inventariable and cantidad != 0 and pk is None:
                raise ValueError('Los servicios no admiten saldo inicial.')
            resultado.append({
                'pk': pk, 'atributos': atributos, 'codigo': codigo, 'barras': barras,
                'precio': dinero.clean(fila.get('precio')), 'costo': dinero.clean(fila.get('costo')),
                'stock': cantidad, 'unidad': unidad, 'activo': fila.get('activo') is not False,
                'visible': fila.get('visible') is True,
            })
        except (ValueError, ValidationError, TypeError) as exc:
            mensaje = '; '.join(exc.messages) if isinstance(exc, ValidationError) else str(exc)
            raise ValidationError(f'Variante {idx}: {mensaje}') from exc
    if set(existentes) - vistos:
        raise ValidationError('Archiva las referencias existentes desde su estado antes de retirarlas.')
    return resultado


@transaction.atomic
def guardar_variantes(base, empresa, filas, usuario, *, tienda_activa=False):
    campos = (
        'categoria', 'descripcion', 'marca', 'modelo', 'tipo_iva_compra', 'impuesto_compra_porcentaje',
        'tipo_iva_venta', 'impuesto_venta_porcentaje', 'aplica_impoconsumo_compra',
        'impoconsumo_compra_porcentaje', 'inventariable',
    )
    for fila in filas:
        nueva = fila['pk'] is None
        variante = (Product(producto_base=base, empresa=empresa, **{k: getattr(base, k) for k in campos})
                    if nueva else Product.objects.select_for_update().get(pk=fila['pk'], producto_base=base, empresa=empresa))
        variante.atributos_variante = fila['atributos']
        valores_nombre = ' · '.join(fila['atributos'].values())[:95]
        variante.nombre = f'{base.nombre[:147 - len(valores_nombre)]} · {valores_nombre}'
        variante.codigo = fila['codigo']
        variante.codigo_barras = fila['barras']
        if nueva:
            variante.imagen = base.imagen.name
            variante.unidad_medida = fila['unidad']
            for campo in ('marca', 'modelo'):
                if campo in fila['atributos']:
                    setattr(variante, campo, fila['atributos'][campo])
        variante.save()
        pe = variante.para_empresa(empresa)
        pe.precio_venta = fila['precio']
        pe.precio_compra = fila['costo']
        pe.activo = fila['activo']
        if tienda_activa:
            pe.visible_en_tienda = fila['visible']
        if nueva:
            pe.costo_promedio = fila['costo']
            pe.stock = fila['stock']
        pe.save()
        if nueva and pe.stock:
            services.registrar_movimiento_pe(
                pe, pe.stock, 'producto', usuario=usuario, detalle='Saldo inicial de la variante', estricta=True,
            )

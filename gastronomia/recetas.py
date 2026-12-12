"""Cálculo y publicación de fichas técnicas. No genera movimientos de inventario."""
from decimal import Decimal, ROUND_HALF_UP

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import OuterRef, Subquery

from inventory.models import ProductoEmpresa, UnidadMedida
from platform_admin.models import RegistroAuditoria
from tenants.models import Empresa

from .models import FichaInsumo, VersionReceta

UNIDADES = {
    UnidadMedida.UND: ('cantidad', Decimal('1')),
    UnidadMedida.GR: ('masa', Decimal('1')),
    UnidadMedida.KG: ('masa', Decimal('1000')),
    UnidadMedida.LB: ('masa', Decimal('453.59237')),
    UnidadMedida.ML: ('volumen', Decimal('1')),
    UnidadMedida.LT: ('volumen', Decimal('1000')),
}
CENTAVO = Decimal('0.01')


def convertir(cantidad, unidad, destino, densidad=None):
    if not isinstance(cantidad, Decimal) or not cantidad.is_finite() or cantidad <= 0:
        raise ValidationError('La cantidad debe ser un Decimal positivo.')
    try:
        dimension, factor = UNIDADES[unidad]
        dimension_destino, divisor = UNIDADES[destino]
    except KeyError as error:
        raise ValidationError('La unidad de medida no es válida.') from error
    base = cantidad * factor
    if dimension != dimension_destino:
        if ({dimension, dimension_destino} != {'masa', 'volumen'} or not isinstance(densidad, Decimal)
                or not densidad.is_finite() or densidad <= 0):
            raise ValidationError('Las unidades son incompatibles. Para masa y volumen define la densidad del ingrediente.')
        base = base * densidad if dimension == 'volumen' else base / densidad
    return base / divisor


def ultimas_versiones(empresa):
    propias = VersionReceta.objects.filter(producto_empresa__empresa=empresa)
    ultima = propias.filter(producto_empresa_id=OuterRef('producto_empresa_id')).values('pk')[:1]
    return propias.filter(pk=Subquery(ultima))


def validar_grafo(empresa, producto_id, ids_ingredientes):
    aristas = {v.producto_empresa_id: [linea['producto_empresa_id'] for linea in v.ingredientes]
               for v in ultimas_versiones(empresa)}
    pendientes = list(ids_ingredientes)
    recorridos = set()
    while pendientes:
        nodo = pendientes.pop()
        if nodo == producto_id:
            raise ValidationError('La receta produciría una dependencia circular.')
        if nodo not in recorridos:
            recorridos.add(nodo)
            pendientes.extend(aristas.get(nodo, ()))


@transaction.atomic
def publicar_receta(empresa, usuario, producto_id, lineas, *, porciones, minutos, instrucciones):
    if type(porciones) is not int or not 1 <= porciones <= 100_000 or not lineas or len(lineas) > 60:
        raise ValidationError('Incluye de 1 a 60 ingredientes y un rendimiento válido.')
    Empresa.objects.select_for_update().get(pk=empresa.pk)
    ids = {producto_id, *(linea['ingrediente'].pk for linea in lineas)}
    productos = {
        pe.pk: pe for pe in ProductoEmpresa.objects.select_for_update(of=('self',))
        .filter(empresa=empresa, activo=True, pk__in=ids).select_related('producto').order_by('pk')
    }
    if ids != productos.keys():
        raise ValidationError('Todos los productos deben estar activos en esta sucursal.')
    densidades = dict(FichaInsumo.objects.filter(producto_empresa_id__in=ids)
                     .values_list('producto_empresa_id', 'densidad_g_ml'))
    validar_grafo(empresa, producto_id, (linea['ingrediente'].pk for linea in lineas))
    captura = []
    costo = Decimal(0)
    for linea in lineas:
        ingrediente = productos[linea['ingrediente'].pk]
        unidad_inventario = ingrediente.producto.unidad_medida
        cantidad_base = convertir(linea['cantidad'], linea['unidad'], unidad_inventario, densidades.get(ingrediente.pk))
        costo_unitario = ingrediente.costo_promedio or ingrediente.precio_compra
        costo += cantidad_base * costo_unitario
        captura.append({
            'producto_empresa_id': ingrediente.pk, 'nombre': ingrediente.producto.nombre,
            'cantidad': str(linea['cantidad']), 'unidad': linea['unidad'],
            'cantidad_inventario': str(cantidad_base), 'unidad_inventario': unidad_inventario,
            'costo_unitario': str(costo_unitario),
        })
    ultima = VersionReceta.objects.filter(producto_empresa_id=producto_id).first()
    costo_total = costo.quantize(CENTAVO, rounding=ROUND_HALF_UP)
    costo_porcion = (costo / porciones).quantize(CENTAVO, rounding=ROUND_HALF_UP)
    if costo_total >= Decimal('1e16') or costo_porcion >= Decimal('1e16'):
        raise ValidationError('El costo de esta receta excede el rango admitido.')
    version = VersionReceta.objects.create(
        producto_empresa_id=producto_id, numero=(ultima.numero + 1 if ultima else 1),
        porciones=porciones, minutos=minutos, instrucciones=instrucciones, ingredientes=captura,
        costo_total=costo_total, costo_porcion=costo_porcion, autor=usuario,
    )
    RegistroAuditoria.objects.create(
        empresa=empresa, usuario=usuario, accion='Publicó una versión de receta gastronómica',
        modelo='gastronomia.VersionReceta', objeto_id=str(version.pk),
        valor_nuevo={'producto_empresa_id': producto_id, 'version': version.numero},
    )
    return version

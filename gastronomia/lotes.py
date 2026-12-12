"""Trazabilidad de existencias físicas y propuesta FEFO de solo lectura."""
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import F, Q, Sum
from django.shortcuts import get_object_or_404
from django.utils import timezone

from inventory.models import ExistenciaBodega, ProductoEmpresa, UnidadMedida
from platform_admin.models import RegistroAuditoria

from .models import LoteGastronomico


def existencias_de(empresa):
    return ExistenciaBodega.objects.filter(
        empresa=empresa, bodega__empresa=empresa, bodega__activa=True, producto__inventariable=True,
        producto_id__in=ProductoEmpresa.objects.filter(empresa=empresa, activo=True).values('producto_id'),
    ).select_related('producto', 'bodega')


def validar_cantidad(cantidad, unidad, *, admite_cero=False):
    if (not isinstance(cantidad, Decimal) or not cantidad.is_finite() or cantidad < 0
            or (not admite_cero and cantidad == 0) or cantidad >= Decimal('1e9')):
        raise ValidationError('Indica una cantidad válida en la unidad de inventario.')
    escala = Decimal('1') if unidad == UnidadMedida.UND else Decimal('0.001')
    if cantidad != cantidad.quantize(escala):
        raise ValidationError('La cantidad excede la precisión de la unidad de inventario.')


@transaction.atomic
def guardar_lote(empresa, usuario, existencia_id, *, codigo, cantidad, elaboracion, vencimiento, lote_id=None):
    existencia = get_object_or_404(existencias_de(empresa).select_for_update(of=('self',)), pk=existencia_id)
    validar_cantidad(cantidad, existencia.producto.unidad_medida, admite_cero=lote_id is not None)
    lote = get_object_or_404(existencia.lotes_gastronomicos, pk=lote_id) if lote_id else LoteGastronomico(existencia=existencia)
    codigo = codigo.strip().upper()
    otros = existencia.lotes_gastronomicos.exclude(pk=lote.pk)
    if otros.filter(codigo=codigo).exists():
        raise ValidationError('Ya existe un lote con ese código en esta existencia.')
    total_actual = otros.aggregate(suma=Sum('cantidad', default=0))['suma'] + (lote.cantidad if lote_id else 0)
    nuevo_total = total_actual - (lote.cantidad if lote_id else 0) + cantidad
    # Permite corregir por etapas un descuadre preexistente, sin aumentarlo.
    if nuevo_total > existencia.stock and nuevo_total >= total_actual:
        raise ValidationError('La cantidad de lotes excedería el stock físico de la bodega.')
    anterior = detalle_lote(lote) if lote_id else None
    lote.codigo, lote.cantidad = codigo, cantidad
    lote.elaboracion, lote.vencimiento = elaboracion, vencimiento
    lote.full_clean()
    lote.save()
    RegistroAuditoria.objects.create(
        empresa=empresa, usuario=usuario, accion='Actualizó trazabilidad de lote gastronómico',
        modelo='gastronomia.LoteGastronomico', objeto_id=str(lote.pk),
        valor_anterior=anterior, valor_nuevo=detalle_lote(lote),
    )
    return lote


def detalle_lote(lote):
    return {'codigo': lote.codigo, 'cantidad': str(lote.cantidad),
            'elaboracion': lote.elaboracion.isoformat() if lote.elaboracion else None,
            'vencimiento': lote.vencimiento.isoformat()}


def estado_existencias(empresa):
    return existencias_de(empresa).annotate(
        trazado=Sum('lotes_gastronomicos__cantidad', default=0),
        vencido=Sum('lotes_gastronomicos__cantidad',
                    filter=Q(lotes_gastronomicos__vencimiento__lt=timezone.localdate()), default=0),
    ).annotate(diferencia=F('stock') - F('trazado'))


@transaction.atomic
def proponer_fefo(empresa, existencia_id, cantidad):
    existencia = get_object_or_404(existencias_de(empresa).select_for_update(of=('self',)), pk=existencia_id)
    validar_cantidad(cantidad, existencia.producto.unidad_medida)
    lotes = list(existencia.lotes_gastronomicos.filter(cantidad__gt=0).order_by(
        'vencimiento', F('elaboracion').asc(nulls_last=True), 'pk'))
    if sum(lote.cantidad for lote in lotes) != existencia.stock:
        raise ValidationError('Los lotes y el stock de la bodega no cuadran. Corrige la trazabilidad antes de usar FEFO.')
    pendiente = cantidad
    propuesta = []
    hoy = timezone.localdate()
    for lote in lotes:
        if lote.vencimiento < hoy:
            continue
        asignada = min(lote.cantidad, pendiente)
        propuesta.append((lote, asignada))
        pendiente -= asignada
        if not pendiente:
            return propuesta
    raise ValidationError('La bodega no tiene suficiente stock en lotes vigentes.')

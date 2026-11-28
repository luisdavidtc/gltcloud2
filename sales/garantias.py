"""Garantías de venta: alta por ítem, reclamos y anulación coherente con devoluciones."""

import calendar
from datetime import date

from django.db import transaction
from django.utils import timezone

from . import historial
from .models import GarantiaVenta, Sale

MESES_PERMITIDOS = (1, 3, 6, 12, 18, 24, 36)


def sumar_meses(fecha, meses):
    m = fecha.month - 1 + meses
    anio, mes = fecha.year + m // 12, m % 12 + 1
    return date(anio, mes, min(fecha.day, calendar.monthrange(anio, mes)[1]))


@transaction.atomic
def crear_garantias(venta, usuario, especificaciones, condiciones='', observaciones=''):
    """`especificaciones`: {id_de_SaleItem: meses}. Devuelve las garantías creadas.
    Un ítem que ya tiene garantía se rechaza (no se duplica)."""
    venta = Sale.objects.select_for_update().select_related('cliente', 'empresa').get(pk=venta.pk)
    if venta.estado != Sale.Estado.COMPLETADA:
        raise ValueError('Solo se registran garantías sobre ventas completadas.')
    items = {i.pk: i for i in venta.items.select_related('producto')}
    inicio = timezone.localtime(venta.fecha).date()
    creadas = []
    for item_id, meses in especificaciones.items():
        meses = int(meses or 0)
        if meses == 0:
            continue
        item = items.get(int(item_id))
        if item is None:
            raise ValueError('Ítem de venta inválido.')
        if meses not in MESES_PERMITIDOS:
            raise ValueError('Duración de garantía inválida.')
        if GarantiaVenta.objects.filter(item_venta=item).exists():
            raise ValueError(f'«{item.producto.nombre}» ya tiene garantía registrada.')
        creadas.append(GarantiaVenta.objects.create(
            empresa=venta.empresa, venta=venta, item_venta=item, producto=item.producto, cliente=venta.cliente,
            fecha_inicio=inicio, fecha_vencimiento=sumar_meses(inicio, meses), condiciones=(condiciones or '').strip(),
            observaciones=(observaciones or '').strip(), creada_por=usuario))
    if not creadas:
        raise ValueError('Selecciona al menos un producto y la duración de su garantía.')
    historial.registrar(
        venta, 'garantia', usuario, motivo='Registro de garantía', anterior={},
        nuevo={'garantias': [{'producto': g.producto.nombre, 'vence': g.fecha_vencimiento} for g in creadas]},
        referencia=venta.numero)
    return creadas


@transaction.atomic
def registrar_reclamo(garantia, usuario, observacion):
    garantia = GarantiaVenta.objects.select_for_update().select_related('venta').get(pk=garantia.pk)
    if garantia.estado != GarantiaVenta.Estado.ACTIVA:
        raise ValueError('Esta garantía ya no está activa.')
    if garantia.fecha_vencimiento < timezone.localdate():
        raise ValueError('La garantía está vencida: no admite reclamos.')
    if len((observacion or '').strip()) < 5:
        raise ValueError('Describe el reclamo (mínimo 5 caracteres).')
    garantia.estado = GarantiaVenta.Estado.RECLAMADA
    garantia.observaciones = (garantia.observaciones + '\n' if garantia.observaciones else '') + \
        f'[{timezone.localtime():%d/%m/%Y}] Reclamo: {observacion.strip()}'
    garantia.save(update_fields=['estado', 'observaciones'])
    historial.registrar(garantia.venta, 'garantia', usuario, motivo=observacion, anterior={'estado': 'activa'},
                        nuevo={'estado': 'reclamada', 'producto': garantia.producto.nombre}, referencia=garantia.venta.numero)
    return garantia


def anular_de_item(item):
    """Una devolución total del ítem, o la anulación de la venta, deja sin efecto su garantía."""
    GarantiaVenta.objects.filter(item_venta=item, estado=GarantiaVenta.Estado.ACTIVA).update(estado=GarantiaVenta.Estado.ANULADA)

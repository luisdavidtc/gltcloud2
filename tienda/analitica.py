"""Medición operativa basada en un identificador aleatorio de sesión."""

import logging
from uuid import UUID, uuid4, uuid5

from django.db import DatabaseError, transaction
from django.utils import timezone

from .analitica_models import CarritoMedido, VisitaTienda
from .resumen import zona_empresa

logger = logging.getLogger(__name__)


def _visitante(request, empresa):
    semilla = request.session.get('tienda_analitica')
    if not semilla:
        semilla = uuid4().hex
        request.session['tienda_analitica'] = semilla
    return uuid5(UUID(semilla), str(empresa.pk))


def registrar_visita(request, empresa):
    if request.method != 'GET':
        return
    dia = timezone.localdate(timezone=zona_empresa(empresa))
    marca = [empresa.pk, dia.isoformat()]
    if request.session.get('tienda_ultima_visita') == marca:
        return
    try:
        with transaction.atomic():
            VisitaTienda.objects.get_or_create(empresa=empresa, dia=dia, visitante=_visitante(request, empresa))
    except DatabaseError:
        logger.warning('No se pudo registrar la visita a Tienda Online.')
    else:
        request.session['tienda_ultima_visita'] = marca


def registrar_carrito(request, empresa, importe):
    try:
        with transaction.atomic():
            visitante = _visitante(request, empresa)
            if importe:
                CarritoMedido.objects.update_or_create(
                    empresa=empresa, visitante=visitante, pedido=None, defaults={'importe': importe},
                )
            else:
                CarritoMedido.objects.filter(
                    empresa=empresa, visitante=visitante, pedido=None,
                ).update(importe=0, actualizado=timezone.now())
    except DatabaseError:
        logger.warning('No se pudo medir el carrito de Tienda Online.')


def vincular_pedido(request, empresa, pedido):
    try:
        with transaction.atomic():
            visitante = _visitante(request, empresa)
            if CarritoMedido.objects.filter(empresa=empresa, pedido=pedido).exists():
                return
            carrito = CarritoMedido.objects.select_for_update().filter(
                empresa=empresa, visitante=visitante, pedido=None,
            ).first()
            if carrito:
                carrito.pedido = pedido
                carrito.save(update_fields=['pedido', 'actualizado'])
            else:
                CarritoMedido.objects.create(empresa=empresa, visitante=visitante, pedido=pedido, importe=pedido.total)
    except DatabaseError:
        logger.warning('No se pudo vincular el pedido a su carrito medido.')

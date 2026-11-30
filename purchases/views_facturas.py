"""Endpoint y revisión de facturas digitalizadas."""

import logging
import uuid

from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.http import require_POST

from accounts.decorators import role_required
from core.modulos import requiere_modulo
from providers.views import ROLES_COMPRAS

from .facturas_ocr import (
    ServicioOCRNoDisponible, asociar_catalogo, extraer_factura, validar_archivo,
)
from .models import AdjuntoCompra, EscaneoFactura
from .tenant_utils import obtener_empresa_actual

logger = logging.getLogger(__name__)


@login_required
@role_required(*ROLES_COMPRAS)
@requiere_modulo('compras')
@require_POST
def scan_factura(request):
    archivo = request.FILES.get('archivo')
    if not archivo:
        return JsonResponse({'error': 'Selecciona un archivo de factura.'}, status=400)
    try:
        mime, extension = validar_archivo(archivo)
    except ValidationError as exc:
        return JsonResponse({'error': exc.messages[0]}, status=400)
    referencia = request.POST.get('referencia_compra')
    try:
        referencia = uuid.UUID(referencia) if referencia else None
    except ValueError:
        return JsonResponse({'error': 'La referencia de compra no es válida.'}, status=400)
    escaneo = EscaneoFactura.objects.create(
        empresa=obtener_empresa_actual(request), usuario=request.user,
        referencia=referencia, nombre_archivo=archivo.name,
    )
    try:
        datos = extraer_factura(archivo, mime)
        asociar_catalogo(datos, escaneo.empresa)
    except (ValidationError, ServicioOCRNoDisponible) as exc:
        ilegible = isinstance(exc, ValidationError)
        escaneo.estado = 'ilegible' if ilegible else 'error_servicio'
        escaneo.save(update_fields=['estado'])
        return JsonResponse({'error': exc.messages[0] if ilegible else str(exc)}, status=422 if ilegible else 503)
    try:
        escaneo.archivo.save(f'{escaneo.pk}.{extension}', archivo, save=False)
    except OSError:
        logger.exception('No se pudo almacenar el escaneo %s', escaneo.pk)
        escaneo.estado = 'error_archivo'
        escaneo.save(update_fields=['estado'])
        return JsonResponse({'error': 'No se pudo guardar el adjunto de la factura.'}, status=503)
    escaneo.estado = 'listo'
    escaneo.extraccion = datos
    escaneo.save(update_fields=['archivo', 'estado', 'extraccion'])
    return JsonResponse({**datos, 'escaneo_id': str(escaneo.pk), 'archivo': escaneo.nombre_archivo})


def buscar_escaneo(request, empresa, compra, *, bloquear=False):
    escaneos = EscaneoFactura.objects.filter(empresa=empresa, estado='listo')
    if bloquear:
        escaneos = escaneos.select_for_update()
    if compra:
        return escaneos.filter(compra=compra).first()
    escaneos = escaneos.filter(usuario=request.user, compra__isnull=True)
    escaneo_id = request.POST.get('escaneo_factura')
    referencia = request.POST.get('referencia_compra')
    try:
        if escaneo_id:
            escaneo = escaneos.filter(pk=uuid.UUID(escaneo_id)).first()
            if escaneo and (escaneo.referencia is None or str(escaneo.referencia) == referencia):
                return escaneo
            raise ValueError
        if referencia:
            return escaneos.filter(referencia=uuid.UUID(referencia)).order_by('-creado').first()
    except ValueError:
        if bloquear:
            raise ValueError('El escaneo no pertenece a esta compra.') from None
    return None


def revisar_lineas(request, escaneo, producto_ids, confirmar):
    """Valida las referencias a todas las líneas originales, incluidas las ocultas por paginación."""
    if not escaneo:
        return {}
    indices = request.POST.getlist('ocr_indice')
    verificados = set(request.POST.getlist('ocr_verificado'))
    originales = {str(i) for i in range(len(escaneo.extraccion['productos']))}
    recibidos = [indice for indice in indices if indice]
    if len(indices) != len(producto_ids) or set(recibidos) != originales or len(recibidos) != len(originales):
        raise ValueError('Conserva todas las líneas detectadas para revisar la factura.')
    if confirmar and any(indice not in verificados or not producto_ids[pos]
                         for pos, indice in enumerate(indices) if indice):
        raise ValueError('Verifica todas las filas y crea los productos nuevos antes de confirmar la compra.')
    return {pos: (int(indice), indice in verificados) for pos, indice in enumerate(indices) if indice}


def registrar_revision(request, escaneo, compra, filas):
    if not escaneo.compra_id:
        AdjuntoCompra.objects.create(
            compra=compra, archivo=escaneo.archivo.name, subido_por=escaneo.usuario,
            tipo=AdjuntoCompra.Tipo.PDF if escaneo.archivo.name.endswith('.pdf') else AdjuntoCompra.Tipo.IMAGEN,
        )
        escaneo.compra = compra
    revision = {
        'usuario': request.user.pk,
        'fecha': timezone.now().isoformat(),
        'estado': compra.estado,
        'proveedor_id': compra.proveedor_id,
        'numero_factura': compra.numero_factura_proveedor,
        'fecha_documento': compra.fecha_documento.isoformat() if compra.fecha_documento else None,
        'descripcion': compra.observaciones,
        'costos_incluyen_iva': compra.costos_incluyen_iva,
        'iva_porcentaje': str(compra.iva_porcentaje),
        'descuento_porcentaje': str(compra.descuento_porcentaje),
        'productos': filas,
    }
    escaneo.revisiones.append(revision)
    escaneo.save(update_fields=['compra', 'revisiones'])


def datos_fila_ocr(escaneo, indice, verificado=False):
    original = escaneo.extraccion['productos'][indice]
    return {'ocr_indice': indice, 'ocr_verificado': verificado, 'confianza_ocr': original['confianza'],
            'nombre_detectado': original['nombre'], 'sku_detectado': original['sku'] or ''}


def datos_escaneo(escaneo):
    return {
        'id': str(escaneo.pk), 'archivo': escaneo.nombre_archivo,
        **{campo: escaneo.extraccion[campo] for campo in ('proveedor', 'nit', 'total', 'iva', 'retencion')},
    } if escaneo else None

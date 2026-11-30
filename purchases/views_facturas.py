"""Endpoint y revisión de facturas digitalizadas."""

import uuid
from datetime import timedelta

from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from django.db import IntegrityError, transaction
from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.debug import sensitive_variables
from django.views.decorators.http import require_POST

from accounts.decorators import role_required
from company.openai_config import (
    CifradoNoDisponible, MENSAJE_SIN_LLAVE, configuracion_ia, credencial_openai,
)
from core.modulos import requiere_modulo
from providers.views import ROLES_COMPRAS

from .facturas_ocr import (
    MAX_ARCHIVO, ServicioOCRNoDisponible, asociar_catalogo, extraer_factura, validar_archivo,
)
from .models import AdjuntoCompra, EscaneoFactura
from .tenant_utils import obtener_empresa_actual


ESTADOS_ACTIVOS = ('cargando', 'procesando')
MAX_PARTE = 4 * 1024 * 1024


@transaction.atomic
def recibir_parte(request, empresa, carga_id, archivo, referencia):
    # Cada POST queda debajo del límite del proxy de Vercel.
    offset = request.POST.get('offset', '')
    if not (offset.isascii() and offset.isdecimal() and len(offset) <= 8 and 0 < archivo.size <= MAX_PARTE):
        raise ValidationError('La parte de la factura no es válida.')
    offset = int(offset)
    ultima = request.POST.get('ultima') == '1'
    parte = archivo.read()
    if offset == 0:
        archivo.seek(0)
        validar_archivo(archivo)
        escaneo = EscaneoFactura.objects.create(
            pk=carga_id, empresa=empresa, usuario=request.user, referencia=referencia,
            nombre_archivo=archivo.name, estado='cargando', contenido_archivo=parte,
        )
    else:
        escaneo = EscaneoFactura.objects.select_for_update().filter(
            pk=carga_id, empresa=empresa, usuario=request.user, estado='cargando', referencia=referencia,
        ).first()
        if not escaneo or len(escaneo.contenido_archivo) != offset:
            return JsonResponse({'error': 'La carga de la factura expiró o está desordenada.'}, status=409)
        if offset + len(parte) > MAX_ARCHIVO:
            raise ValidationError('El documento no puede superar 10 MB.')
        escaneo.contenido_archivo = bytes(escaneo.contenido_archivo) + parte
    if ultima:
        factura = ContentFile(escaneo.contenido_archivo, name=escaneo.nombre_archivo)
        formato = validar_archivo(factura)
        escaneo.estado = 'procesando'
        # Durante el OCR conservamos esta copia en memoria hasta que quede como adjunto.
        escaneo.contenido_archivo = None
        escaneo.save(update_fields=['estado', 'contenido_archivo'])
        return escaneo, factura, formato
    if offset:
        escaneo.save(update_fields=['contenido_archivo'])
    return JsonResponse({'recibido': offset + len(parte)}, status=202)


@login_required
@role_required(*ROLES_COMPRAS)
@requiere_modulo('compras')
@require_POST
@sensitive_variables('credencial')
def scan_factura(request):
    empresa = obtener_empresa_actual(request)
    config = configuracion_ia(empresa)
    if not config.escaneo_activo:
        return JsonResponse({'error': 'El escaneo con IA está desactivado.'}, status=403)
    try:
        credencial = credencial_openai(config)
    except CifradoNoDisponible as exc:
        return JsonResponse({'error': str(exc), 'codigo': 'configurar_openai'}, status=400)
    if not credencial.llave:
        return JsonResponse({'error': MENSAJE_SIN_LLAVE, 'codigo': 'configurar_openai'}, status=400)
    try:
        carga_id = uuid.UUID(request.POST['carga_id']) if 'carga_id' in request.POST else None
        referencia = uuid.UUID(request.POST['referencia_compra']) if request.POST.get('referencia_compra') else None
    except ValueError:
        return JsonResponse({'error': 'La referencia de carga o compra no es válida.'}, status=400)

    activos = EscaneoFactura.objects.filter(usuario=request.user, estado__in=ESTADOS_ACTIVOS)
    activos.filter(creado__lt=timezone.now() - timedelta(minutes=10)).update(
        estado='error_servicio', contenido_archivo=None,
    )
    if carga_id and request.POST.get('cancelar') == '1':
        activos.filter(pk=carga_id, empresa=empresa, estado='cargando').update(
            estado='error_servicio', contenido_archivo=None,
        )
        return JsonResponse({'cancelado': True})

    archivo = request.FILES.get('archivo')
    if not archivo:
        return JsonResponse({'error': 'Selecciona un archivo de factura.'}, status=400)
    try:
        if carga_id:
            recepcion = recibir_parte(request, empresa, carga_id, archivo, referencia)
            if isinstance(recepcion, JsonResponse):
                return recepcion
            escaneo, archivo, (mime, extension) = recepcion
        else:
            mime, extension = validar_archivo(archivo)
            with transaction.atomic():
                escaneo = EscaneoFactura.objects.create(
                    empresa=empresa, usuario=request.user, referencia=referencia,
                    nombre_archivo=archivo.name, estado='procesando',
                )
    except ValidationError as exc:
        return JsonResponse({'error': exc.messages[0]}, status=400)
    except IntegrityError:
        if activos.exists():
            return JsonResponse({'error': 'Ya tienes una factura en proceso de escaneo.'}, status=429)
        if carga_id and EscaneoFactura.objects.filter(pk=carga_id).exists():
            return JsonResponse({'error': 'Inicia una nueva carga para esta factura.'}, status=409)
        raise

    estado_final = 'error_servicio'
    try:
        datos = extraer_factura(archivo, mime, token=credencial.llave)
        asociar_catalogo(datos, empresa)
        archivo.seek(0)
        actualizado = EscaneoFactura.objects.filter(pk=escaneo.pk, estado='procesando').update(
            estado='listo', extraccion=datos, contenido_archivo=archivo.read(),
            archivo=f'compras/escaneos/{escaneo.pk}.{extension}',
        )
        if not actualizado:
            return JsonResponse({'error': 'El escaneo expiró. Vuelve a intentarlo.'}, status=409)
        return JsonResponse({**datos, 'escaneo_id': str(escaneo.pk), 'archivo': escaneo.nombre_archivo})
    except ValidationError as exc:
        estado_final = 'ilegible'
        return JsonResponse({'error': exc.messages[0]}, status=422)
    except ServicioOCRNoDisponible as exc:
        return JsonResponse({'error': str(exc)}, status=503)
    finally:
        EscaneoFactura.objects.filter(pk=escaneo.pk, estado='procesando').update(estado=estado_final)


def buscar_escaneo(request, empresa, compra, *, bloquear=False):
    escaneos = EscaneoFactura.objects.filter(empresa=empresa, estado='listo').defer('contenido_archivo')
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

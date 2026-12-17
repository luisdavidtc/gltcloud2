"""Carta pública de mesa por QR.

La URL del QR es un token portador aleatorio. La vista solo expone atributos de
la carta y los pedidos se persisten como PedidoSalon/LineaSalon; nunca acepta
precios, impuestos ni estados desde el navegador.
"""
import hashlib
import json
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import timezone
from django.utils.crypto import salted_hmac
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import ensure_csrf_cookie
from django.views.decorators.http import require_http_methods, require_POST, require_safe

from core.modulos import empresa_tiene_modulo, requiere_modulo
from platform_admin.models import RegistroAuditoria
from security.privilegios import tiene_permiso

from .models import (
    AccionMenuQR, AvisoMesaQR, ClienteSalonQR, ComandaSalon, ConfiguracionMenuDigital,
    ConfiguracionSalon, EstacionPreparacion, LineaSalon, MesaSalon, PedidoSalon,
    SolicitudUnionQR,
)
from .operacion_salon import ABIERTOS, enviar_comandas

MAX_ITEMS_POR_RONDA = 30
MAX_NOTA = 250


def _mesa(token):
    mesa = get_object_or_404(
        MesaSalon.objects.select_related('zona__empresa'), qr_token=token,
        activa=True, zona__activa=True,
    )
    empresa = mesa.zona.empresa
    config = ConfiguracionMenuDigital.objects.filter(empresa=empresa, activo=True).first()
    salon = ConfiguracionSalon.objects.filter(empresa=empresa, activo=True).exists()
    if not empresa_tiene_modulo(empresa, 'gastronomia') or not config or not salon:
        return mesa, config, False
    if mesa.qr_pausada_hasta and mesa.qr_pausada_hasta > timezone.now():
        return mesa, config, False
    return mesa, config, True


def _digests(request, mesa):
    if not request.session.session_key:
        request.session.create()
    marker = f'gastro_qr_{mesa.pk}'
    if not request.session.get(marker):
        request.session[marker] = True
    key = f'{request.session.session_key}:{mesa.pk}'
    session_hash = salted_hmac('gastronomia.qr.sesion', key, algorithm='sha256').hexdigest()
    ip = request.META.get('REMOTE_ADDR', '')[:64]
    ip_hash = salted_hmac('gastronomia.qr.ip', ip, algorithm='sha256').hexdigest()
    return session_hash, ip_hash


def _cliente(request, mesa):
    digest, _ = _digests(request, mesa)
    return ClienteSalonQR.objects.filter(mesa=mesa, empresa=mesa.zona.empresa,
                                         sesion_digest=digest).select_related('pedido').first()


def _limitar(request, mesa, cliente, accion):
    """Rate limit durable: mesa 60/min, device 10/min and IP 20/min."""
    session_hash, ip_hash = _digests(request, mesa)
    desde = timezone.now() - timedelta(minutes=1)
    with transaction.atomic():
        # Serialize requests for this table on databases with row-level locks.
        MesaSalon.objects.select_for_update().only('pk').get(pk=mesa.pk)
        AccionMenuQR.objects.filter(mesa=mesa, creada__lt=timezone.now() - timedelta(days=7)).delete()
        if AccionMenuQR.objects.filter(mesa=mesa, creada__gte=desde).count() >= 60:
            return False
        if AccionMenuQR.objects.filter(mesa=mesa, cliente_digest=session_hash, creada__gte=desde).count() >= 10:
            return False
        if AccionMenuQR.objects.filter(mesa=mesa, ip_digest=ip_hash, creada__gte=desde).count() >= 20:
            return False
        AccionMenuQR.objects.create(mesa=mesa, cliente_digest=session_hash, ip_digest=ip_hash, accion=accion)
        return True


def _platos_publicos(empresa):
    from .fichas_panel import contexto_fichas
    from .menu import platos_de
    from .recetas import ultimas_versiones

    estados_receta = {}
    try:
        for fila in contexto_fichas(empresa, {})['filas']:
            estados_receta[fila['pe'].pk] = fila['estado'] != 'agotado'
    except (KeyError, AttributeError, TypeError):
        estados_receta = {}
    receta_ids = set(ultimas_versiones(empresa).values_list('producto_empresa_id', flat=True))
    platos = platos_de(empresa).filter(visible=True, producto_empresa__activo=True).select_related(
        'producto_empresa__producto__categoria', 'producto_empresa__producto',
    )
    salida = []
    for plato in platos:
        pe, producto = plato.producto_empresa, plato.producto_empresa.producto
        receta = pe.pk in receta_ids
        if receta:
            disponible = estados_receta.get(pe.pk, False)
        elif producto.inventariable:
            disponible = pe.stock > 0
        else:
            disponible = True
        salida.append({
            'id': plato.pk, 'nombre': producto.nombre, 'categoria': producto.categoria.nombre,
            'categoria_id': producto.categoria_id, 'descripcion': producto.descripcion[:240],
            'precio': str(pe.precio_venta), 'foto': producto.imagen.url if producto.imagen else '',
            'disponible': bool(disponible), 'estacion': plato.estacion,
        })
    return salida


def _receptor_pedido(mesa):
    User = get_user_model()
    return mesa.mesero_asignado or User.objects.filter(
        empresa=mesa.zona.empresa, is_active=True, is_superuser=False,
        role=User.Roles.ADMIN,
    ).order_by('-es_dueno', 'pk').first()


def _crear_sesion_qr(request, mesa, datos):
    session_hash, _ = _digests(request, mesa)
    User = get_user_model()
    receptor = _receptor_pedido(mesa)
    if not receptor:
        raise ValidationError('El restaurante todavía no tiene un usuario responsable asignado.')
    nombre = ' '.join(datos['nombre'].split())
    if datos.get('trampa'):
        raise ValidationError('No se pudo procesar la solicitud. Intenta de nuevo.')
    if len(nombre) < 2:
        raise ValidationError('Escribe tu nombre para que el equipo pueda identificar el pedido.')
    if datos['comensales'] > mesa.capacidad:
        raise ValidationError(f'Esta mesa tiene capacidad para {mesa.capacidad} personas.')
    with transaction.atomic():
        MesaSalon.objects.select_for_update().get(pk=mesa.pk)
        existente = ClienteSalonQR.objects.filter(mesa=mesa, sesion_digest=session_hash).first()
        if existente:
            existente.nombre = nombre[:60]
            existente.comensales = datos['comensales']
            existente.save(update_fields=('nombre', 'comensales', 'actividad'))
            return existente
        pedido_local = PedidoSalon.objects.filter(
            mesa=mesa, origen_qr=False, estado__in=ABIERTOS,
        ).order_by('creado', 'pk').first()
        ya_hay_cliente_qr = bool(pedido_local and ClienteSalonQR.objects.filter(pedido=pedido_local).exists())
        if pedido_local and not ya_hay_cliente_qr:
            pedido = pedido_local
            comensales = pedido_local.comensales
        else:
            pedido = PedidoSalon.objects.create(
                empresa=mesa.zona.empresa, mesa=mesa, mesero=receptor,
                comensales=datos['comensales'], origen_qr=True,
            )
            comensales = datos['comensales']
        cliente = ClienteSalonQR.objects.create(
            empresa=mesa.zona.empresa, mesa=mesa, pedido=pedido,
            sesion_digest=session_hash, nombre=nombre[:60], comensales=comensales,
        )
        RegistroAuditoria.objects.create(
            empresa=mesa.zona.empresa, usuario=None, accion='Un cliente abrió una cuenta desde el menú QR',
            modelo='gastronomia.PedidoSalon', objeto_id=str(pedido.pk),
            valor_nuevo={'mesa': mesa.pk, 'sesion': cliente.pk},
        )
        return cliente


def _cliente_de_token(request, token, *, json_response=False):
    mesa, config, activa = _mesa(token)
    if not activa:
        if json_response:
            return mesa, config, None, JsonResponse({'error': 'El menú de esta mesa no está disponible en este momento.'}, status=404)
        return mesa, config, None, render(request, 'gastronomia/menu_qr_inactivo.html', {
            'empresa': mesa.zona.empresa, 'mesa': mesa,
        }, status=200)
    cliente = _cliente(request, mesa)
    return mesa, config, cliente, None


@ensure_csrf_cookie
@never_cache
@require_http_methods(['GET', 'POST'])
def menu_qr(request, token):
    mesa, config, activo = _mesa(token)
    empresa = mesa.zona.empresa
    if not activo:
        return render(request, 'gastronomia/menu_qr_inactivo.html', {'empresa': empresa, 'mesa': mesa})
    cliente = _cliente(request, mesa)
    error = ''
    personas = []
    if cliente is None:
        personas = ClienteSalonQR.objects.filter(
            mesa=mesa, pedido__estado__in=ABIERTOS, actividad__gte=timezone.now() - timedelta(hours=5),
        ).order_by('nombre', 'pk')
    pedido_abierto = PedidoSalon.objects.filter(
        mesa=mesa, origen_qr=False, estado__in=ABIERTOS,
    ).order_by('creado', 'pk').first()
    comensales_fijados = bool(pedido_abierto and not ClienteSalonQR.objects.filter(pedido=pedido_abierto).exists())
    if request.method == 'POST':
        action = request.POST.get('accion')
        if action == 'identificar':
            from django import forms

            form = forms.Form(request.POST)
            form.fields['nombre'] = forms.CharField(max_length=60, min_length=2)
            form.fields['comensales'] = forms.IntegerField(min_value=1, max_value=mesa.capacidad)
            form.fields['trampa'] = forms.CharField(required=False)
            if not form.is_valid():
                error = 'Revisa tu nombre y la cantidad de personas.'
            elif not _limitar(request, mesa, None, 'identificar'):
                error = 'Espera un momento antes de intentarlo otra vez.'
            else:
                try:
                    cliente = _crear_sesion_qr(request, mesa, form.cleaned_data)
                    target_id = request.POST.get('sumarse_a', '')
                    if target_id:
                        if not target_id.isascii() or not target_id.isdecimal():
                            raise ValidationError('No se encontró esa persona en esta mesa.')
                        target = get_object_or_404(personas, pk=int(target_id))
                        if target.pk == cliente.pk:
                            raise ValidationError('Elige otra persona para solicitar unirse.')
                        SolicitudUnionQR.objects.get_or_create(
                            desde=cliente, hacia=target, defaults={'estado': SolicitudUnionQR.Estado.PENDIENTE},
                        )
                    return redirect(request.path)
                except ValidationError as exc:
                    error = exc.messages[0] if hasattr(exc, 'messages') else str(exc)
        elif action in {'pedido', 'aviso', 'responder_union'}:
            cliente = _cliente(request, mesa)
            if not cliente:
                error = 'Vuelve a escribir tu nombre para iniciar tu sesión de pedido.'
            elif not _limitar(request, mesa, cliente, action):
                error = 'Espera un momento antes de enviar otra solicitud.'
            elif action == 'pedido':
                respuesta = _crear_pedido(request, mesa, config, cliente)
                if respuesta is not None:
                    return respuesta
            elif action == 'aviso':
                return _crear_aviso(request, mesa, cliente)
            else:
                return _responder_union(request, mesa, cliente)

    cliente = cliente or _cliente(request, mesa)
    if cliente:
        cliente.refresh_from_db()
    platos = _platos_publicos(empresa)
    categorias = sorted({(x['categoria_id'], x['categoria']) for x in platos}, key=lambda x: x[1].casefold())
    return render(request, 'gastronomia/menu_qr.html', {
        'empresa': empresa, 'mesa': mesa, 'config': config, 'cliente': cliente,
        'platos': platos, 'categorias': categorias,
        'personas': personas, 'error': error,
        'comensales_inicial': pedido_abierto.comensales if comensales_fijados else 1,
        'comensales_fijados': comensales_fijados,
        'estado_url': reverse('gastronomia:menu_qr_estado', args=[token]),
    })


def _items_from_post(request):
    try:
        entradas = json.loads(request.POST.get('items', '[]'))
    except (TypeError, ValueError):
        raise ValidationError('No pudimos leer los platos seleccionados. Vuelve a intentarlo.')
    if not isinstance(entradas, list) or not entradas or len(entradas) > MAX_ITEMS_POR_RONDA:
        raise ValidationError('Selecciona entre 1 y 30 platos diferentes.')
    salida = []
    vistos = set()
    for item in entradas:
        if not isinstance(item, dict):
            raise ValidationError('Hay un plato inválido en el pedido.')
        raw_id, raw_qty = str(item.get('id', '')), str(item.get('cantidad', ''))
        if not raw_id.isascii() or not raw_id.isdecimal() or len(raw_id) > 18:
            raise ValidationError('Hay un plato inválido en el pedido.')
        if not raw_qty.isascii() or not raw_qty.isdecimal() or len(raw_qty) > 3:
            raise ValidationError('Indica una cantidad válida.')
        plato_id, cantidad = int(raw_id), int(raw_qty)
        nota = str(item.get('nota', '')).strip()
        if cantidad < 1 or cantidad > 99 or len(nota) > MAX_NOTA or plato_id in vistos:
            raise ValidationError('Revisa las cantidades y las notas del pedido.')
        vistos.add(plato_id)
        salida.append((plato_id, cantidad, nota))
    return salida


def _crear_pedido(request, mesa, config, cliente):
    from django.shortcuts import get_object_or_404
    from .menu import platos_de

    try:
        items = _items_from_post(request)
        total_unidades = sum(x[1] for x in items)
        if total_unidades > config.max_unidades_por_persona * cliente.comensales:
            raise ValidationError(
                f'Para {cliente.comensales} personas se permiten hasta '
                f'{config.max_unidades_por_persona * cliente.comensales} unidades por pedido.'
            )
        with transaction.atomic():
            MesaSalon.objects.select_for_update().get(pk=mesa.pk)
            pendiente = PedidoSalon.objects.filter(
                mesa=mesa, estado__in=ABIERTOS,
                lineas__estado_qr=LineaSalon.EstadoQR.PENDIENTE,
            ).values('pk').distinct().count()
            ya_pendiente = cliente.pedido.lineas.filter(estado_qr=LineaSalon.EstadoQR.PENDIENTE).exists()
            if pendiente >= config.max_pedidos_sin_confirmar and not ya_pendiente:
                raise ValidationError('La mesa tiene varios pedidos por confirmar. Un mesero los está revisando.')
            menu = platos_de(mesa.zona.empresa).filter(
                visible=True, producto_empresa__activo=True,
            ).select_related('producto_empresa__producto__categoria')
            disponibles = {row['id']: row['disponible'] for row in _platos_publicos(mesa.zona.empresa)}
            for plato_id, cantidad, nota in items:
                plato = menu.filter(pk=plato_id).first()
                if not plato:
                    raise ValidationError('Uno de los platos ya no está en el menú. Actualiza la página.')
                producto = plato.producto_empresa
                if not disponibles.get(plato_id, False):
                    raise ValidationError(f'{producto.producto.nombre} ya no está disponible. Quita ese plato y vuelve a enviar.')
            for plato_id, cantidad, nota in items:
                plato = menu.get(pk=plato_id)
                pe = plato.producto_empresa
                LineaSalon.objects.create(
                    pedido=cliente.pedido, plato=plato, nombre=pe.producto.nombre,
                    precio=pe.precio_venta, cantidad=cantidad, indicaciones=nota,
                    estacion=plato.estacion, cliente_qr=cliente, estado_qr=LineaSalon.EstadoQR.PENDIENTE,
                )
            cliente.actividad = timezone.now()
            cliente.save(update_fields=('actividad',))
            RegistroAuditoria.objects.create(
                empresa=mesa.zona.empresa, usuario=None, accion='Cliente envió pedido QR por confirmar',
                modelo='gastronomia.PedidoSalon', objeto_id=str(cliente.pedido_id),
                valor_nuevo={'mesa': mesa.pk, 'cliente_qr': cliente.pk,
                             'lineas': [{'plato': x[0], 'cantidad': x[1]} for x in items]},
            )
        return JsonResponse({'ok': True, 'mensaje': 'Pedido enviado. El equipo lo confirmará en un momento.'})
    except ValidationError as exc:
        msg = exc.messages[0] if hasattr(exc, 'messages') else str(exc)
        return JsonResponse({'error': msg}, status=400)


@never_cache
@require_safe
def estado_menu_qr(request, token):
    mesa, config, activa = _mesa(token)
    if not activa:
        return JsonResponse({'error': 'El menú ya no está disponible.'}, status=404)
    cliente = _cliente(request, mesa)
    if not cliente:
        return JsonResponse({'identificado': False})
    miembros = ClienteSalonQR.objects.filter(mesa=mesa, pedido=cliente.pedido)
    lineas = LineaSalon.objects.filter(
        pedido=cliente.pedido, cliente_qr__in=miembros,
    ).select_related('cliente_qr').order_by('pk')
    salidas = [{
        'nombre': linea.nombre, 'cantidad': linea.cantidad, 'precio': str(linea.precio),
        'subtotal': str(linea.subtotal), 'nota': linea.indicaciones,
        'estado': linea.estado_qr, 'motivo': linea.motivo_rechazo_qr,
        'cliente': linea.cliente_qr.nombre if linea.cliente_qr_id else '',
    } for linea in lineas]
    invitaciones = list(SolicitudUnionQR.objects.filter(
        hacia=cliente, estado=SolicitudUnionQR.Estado.PENDIENTE,
    ).select_related('desde').values('id', 'desde__nombre'))
    amistades = list(ClienteSalonQR.objects.filter(
        mesa=mesa, pedido__estado__in=ABIERTOS,
        actividad__gte=timezone.now() - timedelta(hours=5),
    ).exclude(pk=cliente.pk).order_by('nombre', 'pk').values('pk', 'nombre'))
    disponibles = {x['id']: x['disponible'] for x in _platos_publicos(mesa.zona.empresa)}
    aviso_demora = lineas.filter(
        estado_qr=LineaSalon.EstadoQR.PENDIENTE,
        creada__lte=timezone.now() - timedelta(seconds=config.alerta_confirmacion_segundos),
    ).exists()
    return JsonResponse({
        'identificado': True, 'nombre': cliente.nombre, 'mesa': mesa.nombre,
        'lineas': salidas, 'invitaciones': invitaciones, 'personas': amistades,
        'disponibilidad': disponibles, 'aviso_demora': aviso_demora,
    })


@require_POST
def aviso_menu_qr(request, token):
    mesa, config, cliente, error = _cliente_de_token(request, token, json_response=True)
    if error:
        return error
    if not cliente:
        return JsonResponse({'error': 'Inicia tu pedido antes de llamar al equipo.'}, status=401)
    if not _limitar(request, mesa, cliente, 'aviso'):
        return JsonResponse({'error': 'Espera un momento antes de enviar otra solicitud.'}, status=429)
    tipo = request.POST.get('tipo')
    if tipo not in AvisoMesaQR.Tipo.values:
        return JsonResponse({'error': 'Selecciona una solicitud válida.'}, status=400)
    ahora = timezone.now()
    with transaction.atomic():
        MesaSalon.objects.select_for_update().get(pk=mesa.pk)
        pendiente = AvisoMesaQR.objects.filter(mesa=mesa, tipo=tipo, atendida__isnull=True).order_by('-creada').first()
        if pendiente:
            AvisoMesaQR.objects.filter(pk=pendiente.pk).update(creada=ahora, cliente=cliente)
            aviso = pendiente
        else:
            aviso = AvisoMesaQR.objects.create(
                mesa=mesa, pedido=cliente.pedido, cliente=cliente, tipo=tipo,
            )
        if tipo == AvisoMesaQR.Tipo.CUENTA and cliente.pedido.estado in (PedidoSalon.Estado.ABIERTO, PedidoSalon.Estado.CUENTA):
            cliente.pedido.estado = PedidoSalon.Estado.CUENTA
            cliente.pedido.save(update_fields=('estado',))
    RegistroAuditoria.objects.create(
        empresa=mesa.zona.empresa, usuario=None,
        accion='Cliente solicitó atención desde QR', modelo='gastronomia.AvisoMesaQR',
        objeto_id=str(aviso.pk), valor_nuevo={'tipo': tipo, 'mesa': mesa.pk},
    )
    return JsonResponse({'ok': True, 'mensaje': 'Aviso enviado al equipo.'})


@require_POST
def responder_union_qr(request, token):
    mesa, config, cliente, error = _cliente_de_token(request, token, json_response=True)
    if error:
        return error
    if not cliente:
        return JsonResponse({'error': 'No encontramos una sesión activa.'}, status=401)
    if not _limitar(request, mesa, cliente, 'responder_union'):
        return JsonResponse({'error': 'Espera un momento antes de responder.'}, status=429)
    solicitud_id = request.POST.get('solicitud', '')
    aceptar = request.POST.get('respuesta') == 'aceptar'
    if not solicitud_id.isascii() or not solicitud_id.isdecimal():
        return JsonResponse({'error': 'La solicitud ya no está disponible.'}, status=404)
    with transaction.atomic():
        solicitud = get_object_or_404(
            SolicitudUnionQR.objects.select_for_update().select_related('desde__pedido', 'hacia__pedido'),
            pk=int(solicitud_id), hacia=cliente, desde__mesa=mesa,
            estado=SolicitudUnionQR.Estado.PENDIENTE,
        )
        if aceptar:
            pedido_origen = solicitud.desde.pedido
            pedido_destino = solicitud.hacia.pedido
            if pedido_origen.estado not in ABIERTOS or pedido_destino.estado not in ABIERTOS:
                return JsonResponse({'error': 'Una de las cuentas ya se cerró.'}, status=409)
            ids_miembros = list(ClienteSalonQR.objects.filter(pedido=pedido_origen).values_list('pk', flat=True))
            LineaSalon.objects.filter(pedido=pedido_origen, cliente_qr_id__in=ids_miembros).update(pedido=pedido_destino)
            ClienteSalonQR.objects.filter(pk__in=ids_miembros).update(pedido=pedido_destino)
            pedido_origen.estado = PedidoSalon.Estado.UNIDO
            pedido_origen.cerrado = timezone.now()
            pedido_origen.save(update_fields=('estado', 'cerrado'))
        solicitud.estado = SolicitudUnionQR.Estado.ACEPTADA if aceptar else SolicitudUnionQR.Estado.RECHAZADA
        solicitud.respondida = timezone.now()
        solicitud.save(update_fields=('estado', 'respondida'))
        RegistroAuditoria.objects.create(
            empresa=mesa.zona.empresa, usuario=None,
            accion='Cliente respondió solicitud para unirse a cuenta QR',
            modelo='gastronomia.SolicitudUnionQR', objeto_id=str(solicitud.pk),
            valor_nuevo={'aceptada': aceptar, 'mesa': mesa.pk},
        )
    return JsonResponse({'ok': True, 'mensaje': 'Solicitud respondida.'})


@login_required
@requiere_modulo('gastronomia')
@require_POST
def regenerar_qr(request, mesa_id):
    empresa = getattr(request, 'empresa', None)
    if not empresa or not tiene_permiso(request, 'gastronomia.configurar'):
        raise PermissionDenied
    mesa = get_object_or_404(MesaSalon, pk=mesa_id, zona__empresa=empresa)
    regenerar_token_mesa(request, mesa)
    return redirect('gastronomia:configurar_salon')


def regenerar_token_mesa(request, mesa):
    from secrets import token_urlsafe

    anteriores = mesa.qr_token
    mesa.qr_token = token_urlsafe(32)
    mesa.save(update_fields=('qr_token',))
    RegistroAuditoria.objects.create(
        empresa=mesa.zona.empresa, usuario=request.user,
        accion='Regeneró el código QR de mesa', modelo='gastronomia.MesaSalon', objeto_id=str(mesa.pk),
        valor_anterior={'token_configurado': bool(anteriores)}, valor_nuevo={'token_regenerado': True},
    )


def _data_uri(url):
    import base64
    from io import BytesIO
    import qrcode

    stream = BytesIO()
    qrcode.make(url, box_size=6, border=3).save(stream, format='PNG')
    return 'data:image/png;base64,' + base64.b64encode(stream.getvalue()).decode('ascii')


@login_required
@requiere_modulo('gastronomia')
@never_cache
@require_safe
def imprimir_qr(request, mesa_id=None):
    empresa = getattr(request, 'empresa', None)
    if not empresa or not tiene_permiso(request, 'gastronomia.configurar'):
        raise PermissionDenied
    mesas = MesaSalon.objects.filter(zona__empresa=empresa, zona__activa=True, activa=True).select_related('zona')
    if mesa_id:
        mesas = mesas.filter(pk=mesa_id)
    filas = []
    for mesa in mesas.order_by('zona__nombre', 'nombre'):
        url = request.build_absolute_uri(reverse('gastronomia:menu_qr', args=[mesa.qr_token]))
        filas.append({'mesa': mesa, 'qr': _data_uri(url), 'url': url})
    return render(request, 'gastronomia/imprimir_qr.html', {'empresa': empresa, 'filas': filas})


@login_required
@requiere_modulo('gastronomia')
@require_safe
def confirmar_pedidos_qr(request):
    empresa = getattr(request, 'empresa', None)
    if not empresa or not tiene_permiso(request, 'gastronomia.panel'):
        raise PermissionDenied
    User = get_user_model()
    role = getattr(request, 'rol_en_empresa', None) or request.user.role
    es_admin = tiene_permiso(request, 'gastronomia.configurar')
    es_cajero = role == User.Roles.CAJERO
    es_mesero = role == User.Roles.MESERO
    if not (es_admin or es_cajero or es_mesero):
        raise PermissionDenied
    from django.views.decorators.http import require_http_methods
    from django.shortcuts import render

    pendientes = LineaSalon.objects.filter(
        pedido__empresa=empresa, pedido__estado__in=ABIERTOS,
        estado_qr=LineaSalon.EstadoQR.PENDIENTE, anulada__isnull=True,
    ).select_related('pedido__mesa__zona', 'pedido__mesero', 'cliente_qr').order_by('pedido__creado', 'pk')
    if es_mesero and not es_admin:
        pendientes = pendientes.filter(
            Q(pedido__mesa__mesero_asignado=request.user)
            | Q(pedido__mesa__mesero_asignado__isnull=True),
        )
    return render(request, 'gastronomia/pedidos_qr_pendientes.html', {'lineas': pendientes})


@login_required
@requiere_modulo('gastronomia')
@require_POST
def resolver_linea_qr(request, linea_id):
    empresa = getattr(request, 'empresa', None)
    if not empresa or not tiene_permiso(request, 'gastronomia.panel'):
        raise PermissionDenied
    linea = get_object_or_404(
        LineaSalon.objects.select_related('pedido__mesa'), pk=linea_id,
        pedido__empresa=empresa, estado_qr=LineaSalon.EstadoQR.PENDIENTE,
    )
    User = get_user_model()
    role = getattr(request, 'rol_en_empresa', None) or request.user.role
    es_admin = tiene_permiso(request, 'gastronomia.configurar')
    es_cajero = role == User.Roles.CAJERO
    es_mesero = role == User.Roles.MESERO
    mesa = linea.pedido.mesa
    mesa_asignada = mesa and mesa.mesero_asignado_id
    if not (es_admin or es_cajero or (es_mesero and (mesa_asignada is None or mesa_asignada == request.user.pk))):
        raise PermissionDenied
    with transaction.atomic():
        pedido = PedidoSalon.objects.select_for_update().get(pk=linea.pedido_id, empresa=empresa)
        linea = LineaSalon.objects.select_for_update().get(pk=linea.pk, pedido=pedido)
        accion = request.POST.get('accion')
        if accion == 'confirmar':
            try:
                cantidad = int(request.POST.get('cantidad', linea.cantidad))
            except (TypeError, ValueError):
                return JsonResponse({'error': 'Cantidad inválida.'}, status=400)
            if cantidad < 1 or cantidad > 99:
                return JsonResponse({'error': 'La cantidad debe estar entre 1 y 99.'}, status=400)
            linea.cantidad = cantidad
            nota = request.POST.get('indicaciones', linea.indicaciones).strip()
            if len(nota) > MAX_NOTA:
                return JsonResponse({'error': 'La nota es demasiado larga.'}, status=400)
            linea.indicaciones = nota
            linea.estado_qr = LineaSalon.EstadoQR.CONFIRMADA
            linea.qr_confirmada_por = request.user
            linea.qr_confirmada_en = timezone.now()
            linea.save(update_fields=('cantidad', 'indicaciones', 'estado_qr', 'qr_confirmada_por', 'qr_confirmada_en'))
            enviar_comandas(request, pedido, solo_lineas=[linea.pk])
            RegistroAuditoria.objects.create(
                empresa=empresa, usuario=request.user, accion='Confirmó pedido QR y envió comanda',
                modelo='gastronomia.LineaSalon', objeto_id=str(linea.pk),
                valor_nuevo={'pedido': pedido.pk, 'cantidad': linea.cantidad, 'comanda': linea.comanda_id},
            )
        elif accion == 'rechazar':
            motivo = request.POST.get('motivo', '').strip()[:150]
            if len(motivo) < 3:
                return JsonResponse({'error': 'Escribe un motivo breve para el cliente.'}, status=400)
            linea.estado_qr = LineaSalon.EstadoQR.RECHAZADA
            linea.motivo_rechazo_qr = motivo
            linea.qr_confirmada_por = request.user
            linea.qr_confirmada_en = timezone.now()
            linea.save(update_fields=('estado_qr', 'motivo_rechazo_qr', 'qr_confirmada_por', 'qr_confirmada_en'))
            desde = timezone.now() - timedelta(hours=24)
            rechazos = LineaSalon.objects.filter(
                pedido__mesa=pedido.mesa, estado_qr=LineaSalon.EstadoQR.RECHAZADA, qr_confirmada_en__gte=desde,
            ).count()
            if rechazos >= 5 and pedido.mesa:
                pedido.mesa.qr_pausada_hasta = timezone.now() + timedelta(minutes=30)
                pedido.mesa.save(update_fields=('qr_pausada_hasta',))
                AvisoMesaQR.objects.get_or_create(mesa=pedido.mesa, tipo=AvisoMesaQR.Tipo.MESERO,
                                                   atendida__isnull=True, defaults={'pedido': pedido})
            RegistroAuditoria.objects.create(
                empresa=empresa, usuario=request.user, accion='Rechazó línea de pedido QR',
                modelo='gastronomia.LineaSalon', objeto_id=str(linea.pk),
                valor_nuevo={'pedido': pedido.pk, 'motivo': motivo},
            )
        else:
            return JsonResponse({'error': 'Acción inválida.'}, status=400)
    return redirect('gastronomia:pedidos_qr_pendientes')


@login_required
@requiere_modulo('gastronomia')
@require_POST
def atender_aviso_qr(request, aviso_id):
    from .cobro_salon import puede_cobrar_cuenta

    empresa = getattr(request, 'empresa', None)
    if not empresa or not tiene_permiso(request, 'gastronomia.panel'):
        raise PermissionDenied
    aviso = get_object_or_404(
        AvisoMesaQR.objects.select_related('mesa', 'pedido'), pk=aviso_id,
        mesa__zona__empresa=empresa, atendida__isnull=True,
    )
    if aviso.tipo == AvisoMesaQR.Tipo.CUENTA:
        if not puede_cobrar_cuenta(request, empresa):
            raise PermissionDenied
    elif not (tiene_permiso(request, 'gastronomia.configurar')
              or aviso.mesa.mesero_asignado_id in (None, request.user.pk)
              or aviso.pedido and aviso.pedido.mesero_id == request.user.pk):
        raise PermissionDenied
    aviso.atendida = timezone.now()
    aviso.atendida_por = request.user
    aviso.save(update_fields=('atendida', 'atendida_por'))
    RegistroAuditoria.objects.create(
        empresa=empresa, usuario=request.user, accion='Atendió solicitud desde QR',
        modelo='gastronomia.AvisoMesaQR', objeto_id=str(aviso.pk),
        valor_nuevo={'tipo': aviso.tipo, 'mesa': aviso.mesa_id},
    )
    if aviso.pedido_id and aviso.tipo == AvisoMesaQR.Tipo.CUENTA:
        return redirect('gastronomia:cobrar_salon', pk=aviso.pedido_id)
    return redirect('gastronomia:panel')

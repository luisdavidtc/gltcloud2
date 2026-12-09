import base64
import hashlib
import secrets
import unicodedata
from decimal import Decimal, InvalidOperation

from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import OuterRef, Q, Subquery
from django.urls import reverse
from django.utils import timezone
from django.utils.crypto import constant_time_compare, salted_hmac

from core.modulos import empresa_tiene_modulo

from .domicilios_models import ConfiguracionDomicilios, Domiciliario, EventoDomicilio, NotificacionDomicilio, OperacionDomicilio, ServicioDomicilio
from .models import PedidoOnline, TiendaConfig
from . import domicilios_geo as geo
from . import services as tienda

CODIGO_MODULO = 'domicilios_glt'

E = ServicioDomicilio.Estado
P = PedidoOnline.Estado
TRANSICIONES = {
    E.ASIGNADO: (E.ACEPTADO, E.RECHAZADO),
    E.ACEPTADO: (E.HACIA_TIENDA, E.INCIDENCIA),
    E.HACIA_TIENDA: (E.RECOGIDO, E.INCIDENCIA),
    E.RECOGIDO: (E.HACIA_CLIENTE, E.INCIDENCIA),
    E.HACIA_CLIENTE: (E.ENTREGADO, E.INCIDENCIA),
    E.INCIDENCIA: (),
}


def clave(texto):
    normal = unicodedata.normalize('NFKD', texto.casefold())
    return ' '.join(''.join(c for c in normal if not unicodedata.combining(c)).split())


def modulo_activo(empresa):
    return empresa_tiene_modulo(empresa, CODIGO_MODULO)


def configuracion_activa(empresa):
    if not modulo_activo(empresa):
        return None
    return ConfiguracionDomicilios.objects.filter(empresa=empresa, activo=True).first()


def zona_para(config, ciudad, barrio):
    zonas = config.zonas.filter(activa=True, clave_ciudad=clave(ciudad))
    return zonas.filter(clave_barrio=clave(barrio)).first() or zonas.filter(clave_barrio='').first()


def zonas_candidatas(config, ciudad, barrio):
    """Zona del barrio (si existe) y, después, la de toda la ciudad."""
    zonas = config.zonas.filter(activa=True, clave_ciudad=clave(ciudad))
    candidatas = []
    if clave(barrio):
        candidatas += list(zonas.filter(clave_barrio=clave(barrio))[:1])
    candidatas += list(zonas.filter(clave_barrio='')[:1])
    return candidatas


def preparacion(empresa, config=None, *, local_con_coordenadas=None):
    """Lista de verificación para poder activar el módulo.

    `local_con_coordenadas` permite evaluar el valor que se está guardando en el
    formulario en lugar del que ya está en la base de datos.
    """
    if local_con_coordenadas is None:
        local_con_coordenadas = bool(config and config.latitud is not None and config.longitud is not None)
    tienda_cfg = TiendaConfig.objects.filter(empresa=empresa).first()
    zonas = bool(config and config.pk and config.zonas.filter(activa=True).exists())
    repartidores = Domiciliario.objects.filter(empresa=empresa, activo=True, usuario__is_active=True).exists()
    return [
        {'clave': 'local', 'ok': bool(local_con_coordenadas),
         'texto': 'Ubicación del local marcada en el mapa'},
        {'clave': 'zonas', 'ok': zonas, 'texto': 'Al menos una zona de cobertura activa'},
        {'clave': 'repartidores', 'ok': repartidores, 'texto': 'Al menos un domiciliario activo'},
        {'clave': 'envio', 'ok': bool(tienda_cfg and tienda_cfg.permite_envio),
         'texto': 'Envío a domicilio habilitado en la configuración de la tienda'},
    ]


def validar_entrega(config, datos):
    ciudad = datos.get('ciudad_entrega') or ''
    barrio = datos.get('barrio_entrega') or ''
    if not ciudad:
        raise ValidationError({'ciudad_entrega': 'Selecciona la ciudad.'})
    if datos.get('tipo_entrega') == PedidoOnline.Entrega.RECOGIDA:
        if clave(ciudad) != clave(config.ciudad):
            raise ValidationError({'tipo_entrega': 'La recogida solo está disponible en la ciudad del establecimiento.'})
        return None
    if datos.get('tipo_entrega') != PedidoOnline.Entrega.ENVIO:
        return None
    errores = {}
    if not barrio:
        errores['barrio_entrega'] = 'Indica el barrio.'
    if not datos.get('direccion_entrega'):
        errores['direccion_entrega'] = 'Indica la dirección completa.'
    try:
        latitud = Decimal(str(datos.get('latitud_entrega')))
        longitud = Decimal(str(datos.get('longitud_entrega')))
        coordenadas_validas = (
            latitud.is_finite() and longitud.is_finite()
            and -90 <= latitud <= 90 and -180 <= longitud <= 180
            and latitud.as_tuple().exponent >= -6 and longitud.as_tuple().exponent >= -6
        )
    except InvalidOperation:
        coordenadas_validas = False
    if not coordenadas_validas:
        errores['latitud_entrega'] = 'Marca la ubicación de la entrega en el mapa.'
    elif not geo.en_colombia(latitud, longitud):
        coordenadas_validas = False
        errores['latitud_entrega'] = 'La ubicación marcada está fuera de Colombia. Márcala de nuevo en el mapa.'
    if not datos.get('notas_cliente'):
        errores['notas_cliente'] = 'Indica cómo localizar la dirección de entrega.'
    candidatas = zonas_candidatas(config, ciudad, barrio)
    zona = None
    if not candidatas:
        errores['ciudad_entrega'] = 'La tienda no cubre esa ciudad y barrio.'
    elif coordenadas_validas:
        motivos = []
        for candidata in candidatas:
            motivo = geo.fuera_de_cobertura(candidata, config, latitud, longitud)
            if motivo is None:
                zona = candidata
                break
            motivos.append(motivo)
        if zona is None:
            errores['latitud_entrega'] = motivos[0]
    else:
        zona = candidatas[0]
    if errores:
        raise ValidationError(errores)
    return zona


PIN_MAX_INTENTOS = 5


def _cifrado_pin(servicio):
    clave_pin = salted_hmac('tienda.domicilios.pin.v1', str(servicio.token), algorithm='sha256').digest()
    return Fernet(base64.urlsafe_b64encode(clave_pin))


def _leer_pin(servicio):
    try:
        return _cifrado_pin(servicio).decrypt(servicio.pin_cifrado.encode('ascii')).decode('ascii')
    except InvalidToken:
        return ''


def pin_requiere_despacho(servicio):
    return bool(servicio.pin_cifrado and (
        servicio.pin_intentos >= PIN_MAX_INTENTOS or not _leer_pin(servicio)
    ))


def _nuevo_pin(servicio):
    anterior = _leer_pin(servicio) if servicio.pin_cifrado else ''
    numero = secrets.randbelow(9_999 if anterior else 10_000)
    if anterior and numero >= int(anterior):
        numero += 1
    pin = f'{numero:04d}'
    return _cifrado_pin(servicio).encrypt(pin.encode('ascii')).decode('ascii')


@transaction.atomic
def renovar_pin(*, empresa, pedido_id, usuario, nota):
    nota = nota.strip()
    if not nota or len(nota) > 1000:
        raise ValueError('Escribe un motivo de hasta 1000 caracteres para renovar el código.')
    pedido = PedidoOnline.objects.select_for_update().get(pk=pedido_id, empresa=empresa)
    servicio = pedido.domicilios.select_for_update().filter(abierto=True).first()
    if not servicio or not pin_requiere_despacho(servicio):
        raise ValueError('El servicio no tiene un código bloqueado o ilegible.')
    servicio.pin_cifrado = _nuevo_pin(servicio)
    servicio.pin_intentos = 0
    servicio.save(update_fields=['pin_cifrado', 'pin_intentos'])
    # Se registra la operación sin introducir un hito ni enviar otro aviso de estado.
    OperacionDomicilio.objects.create(
        empresa=empresa, usuario=usuario, accion='Código de entrega renovado', objeto_id=servicio.pk,
        nota=nota,
    )


@transaction.atomic
def cambiar_disponibilidad(domiciliario, disponible, usuario):
    propio = Domiciliario.objects.select_for_update().get(
        pk=domiciliario.pk, empresa=domiciliario.empresa, usuario=usuario, activo=True,
    )
    if not disponible and propio.servicios.filter(abierto=True).exists():
        raise ValueError('Termina tu servicio actual para marcarte como no disponible.')
    if propio.disponible != disponible:
        propio.disponible = disponible
        propio.save(update_fields=['disponible'])
        OperacionDomicilio.objects.create(
            empresa=propio.empresa, usuario=usuario, objeto_id=propio.pk,
            accion='Disponible en portal' if disponible else 'No disponible en portal',
        )


def disponibles(empresa):
    return Domiciliario.objects.filter(empresa=empresa, activo=True, disponible=True, usuario__is_active=True,
        usuario__role='domiciliario', usuario__empresa=empresa,).exclude(
        servicios__abierto=True,
    ).select_related('usuario')


# Qué estados avisan a quién. El domiciliario recibe todo lo que NO provoca él mismo.
ESTADOS_DESPACHO = (E.RECHAZADO, E.INCIDENCIA, E.ENTREGADO)
ESTADOS_CLIENTE = (E.ASIGNADO, E.HACIA_CLIENTE, E.ENTREGADO)
ROLES_DESPACHO = ('admin', 'gerente')


def plantilla_whatsapp_cliente():
    """Plantilla de Meta para avisar al cliente; sin ella el cliente solo recibe correo."""
    return getattr(settings, 'DOMICILIOS_WHATSAPP_PLANTILLA_CLIENTE', '')


def _despachadores(empresa):
    return get_user_model().objects.filter(empresa=empresa, is_active=True, role__in=ROLES_DESPACHO)


def _destinatarios(evento, servicio, usuario, enlace_base):
    """Lista de (destinatario, correo, teléfono_para_whatsapp, enlace) para un evento."""
    pedido = servicio.pedido
    destinatarios = []
    conductor = servicio.domiciliario.usuario
    if usuario.pk != conductor.pk:
        destinatarios.append(('repartidor', conductor.email, conductor.telefono,
                              enlace_base(reverse('tienda:domiciliario_servicio', args=[servicio.token]))))
    if evento.estado in ESTADOS_DESPACHO:
        enlace = enlace_base(reverse('tienda:domicilio_asignacion', args=[pedido.pk]))
        for persona in _despachadores(pedido.empresa).exclude(pk=usuario.pk):
            destinatarios.append(('despachador', persona.email, '', enlace))
    if evento.estado in ESTADOS_CLIENTE and not EventoDomicilio.objects.filter(
            servicio__pedido=pedido, estado=evento.estado).exclude(pk=evento.pk).exists():
        enlace = enlace_base(reverse('tienda_publica:pedido', args=[pedido.empresa.slug, pedido.token]))
        destinatarios.append(('cliente', pedido.cliente_email,
                              pedido.cliente_telefono if plantilla_whatsapp_cliente() else '', enlace))
    return destinatarios


def _evento(servicio, usuario, *, enlace_base, nota='', foto=None, latitud=None, longitud=None):
    evento = EventoDomicilio.objects.create(servicio=servicio, usuario=usuario, estado=servicio.estado,
                                           nota=nota, foto=foto, latitud=latitud, longitud=longitud)
    config = ConfiguracionDomicilios.objects.get(empresa=servicio.pedido.empresa)
    for destinatario, correo, telefono, enlace in _destinatarios(evento, servicio, usuario, enlace_base):
        for canal, activo, valor in (('correo', config.correo, correo), ('whatsapp', config.whatsapp, telefono)):
            if activo and valor:
                NotificacionDomicilio.objects.get_or_create(
                    evento=evento, canal=canal, destino=valor,
                    defaults={'destinatario': destinatario, 'enlace': enlace, 'disponible_desde': timezone.now()},
                )
    return evento


def _cerrar(servicio, estado, usuario, enlace_base, nota=''):
    servicio.estado = estado
    servicio.abierto = False
    servicio.cerrado = timezone.now()
    servicio.save(update_fields=['estado', 'abierto', 'cerrado'])
    return _evento(servicio, usuario, enlace_base=enlace_base, nota=nota)


@transaction.atomic
def asignar(*, empresa, pedido_id, domiciliario_id, usuario, enlace_base):
    pedido = PedidoOnline.objects.select_for_update().get(pk=pedido_id, empresa=empresa)
    config = configuracion_activa(empresa)
    if (not config or pedido.tipo_entrega != PedidoOnline.Entrega.ENVIO or pedido.estado != P.LISTO
            or not pedido.stock_reservado or (pedido.medio_pago == tienda.MEDIO_EN_LINEA and pedido.estado_pago != 'aprobado')):
        raise ValueError('El pedido debe ser un envío listo para entregar y con pago válido.')
    actual = pedido.domicilios.select_for_update().filter(abierto=True).first()
    if actual and (actual.recogido or actual.domiciliario_id == domiciliario_id):
        raise ValueError('No se puede reasignar este servicio.')
    # Serializa la asignación con el interruptor antes de consultar la disponibilidad.
    Domiciliario.objects.select_for_update().filter(empresa=empresa, pk=domiciliario_id).first()
    domiciliario = disponibles(empresa).filter(pk=domiciliario_id).first()
    if not domiciliario:
        raise ValueError('El domiciliario no está disponible.')
    if actual:
        _cerrar(actual, E.REASIGNADO, usuario, enlace_base)
    destino = ', '.join(filter(None, [pedido.direccion_entrega, pedido.barrio_entrega, pedido.ciudad_entrega]))
    servicio = ServicioDomicilio(
        pedido=pedido, domiciliario=domiciliario, origen=f'{config.direccion}, {config.ciudad}',
        destino=destino, tarifa=pedido.tarifa_domicilio,
    )
    if config.exigir_pin_entrega:
        servicio.pin_cifrado = _nuevo_pin(servicio)
    servicio.save()
    from .guias_servicio import generar_interna

    generar_interna(pedido, usuario, origen=config)
    _evento(servicio, usuario, enlace_base=enlace_base)
    return servicio


@transaction.atomic
def cancelar(*, empresa, pedido_id, usuario, enlace_base):
    pedido = PedidoOnline.objects.select_for_update().get(pk=pedido_id, empresa=empresa)
    servicio = pedido.domicilios.select_for_update().filter(abierto=True).first()
    if not servicio or servicio.recogido:
        raise ValueError('Solo se puede cancelar antes de recoger el pedido.')
    _cerrar(servicio, E.CANCELADO, usuario, enlace_base)


def avanzar(*, domiciliario, token, estado, usuario, enlace_base, nota='', foto=None,
            latitud=None, longitud=None, pin=''):
    with transaction.atomic():
        resultado = _avanzar(domiciliario, token, estado, usuario, enlace_base, nota, foto,
                             latitud, longitud, pin)
    if isinstance(resultado, str):
        # El intento fallido ya se guardó bajo el mismo bloqueo que protege la entrega.
        raise ValueError(resultado)
    return resultado


def _avanzar(domiciliario, token, estado, usuario, enlace_base, nota, foto, latitud, longitud, pin):
    pedido = PedidoOnline.objects.select_for_update().get(
        domicilios__token=token, domicilios__domiciliario=domiciliario, empresa=domiciliario.empresa,
    )
    servicio = pedido.domicilios.select_for_update().get(token=token, domiciliario=domiciliario)
    if not servicio.abierto or estado not in TRANSICIONES.get(servicio.estado, ()):
        raise ValueError('Ese cambio de estado no está disponible.')
    nota = nota.strip()
    if estado == E.INCIDENCIA and not nota:
        raise ValueError('Describe la incidencia.')
    if estado == E.ENTREGADO and not foto:
        raise ValueError('Adjunta una foto de la entrega.')
    if (latitud is None) != (longitud is None) or (estado == E.ENTREGADO and latitud is None):
        raise ValueError('Registra tu ubicación. Activa el permiso del navegador y vuelve a intentarlo.')
    if latitud is not None:
        try:
            latitud, longitud = Decimal(str(latitud)), Decimal(str(longitud))
            if not (-90 <= latitud <= 90 and -180 <= longitud <= 180):
                raise InvalidOperation
        except InvalidOperation as exc:
            raise ValueError('Las coordenadas de la evidencia no son válidas.') from exc
    if estado == E.ENTREGADO and servicio.pin_cifrado:
        bloqueo = 'Código bloqueado. Contacta a despacho para que emita uno nuevo o reporta una incidencia.'
        if servicio.pin_intentos >= PIN_MAX_INTENTOS:
            return bloqueo
        esperado = _leer_pin(servicio)
        if not esperado:
            return 'El código no está disponible. Pide a despacho que emita uno nuevo.'
        if not pin:
            return 'Digita el código de cuatro dígitos que te da el cliente.'
        if len(pin) != 4 or not constant_time_compare(pin, esperado):
            servicio.pin_intentos += 1
            servicio.save(update_fields=['pin_intentos'])
            restantes = PIN_MAX_INTENTOS - servicio.pin_intentos
            return f'Código incorrecto. Intentos restantes: {restantes}.' if restantes else bloqueo
    if estado == E.RECOGIDO:
        tienda.cambiar_estado(pedido.pk, pedido.empresa, P.ENVIADO, usuario, desde_domicilio=True)
        servicio.recogido = True
    if estado == E.ENTREGADO:
        tienda.cambiar_estado(pedido.pk, pedido.empresa, P.ENTREGADO, usuario, desde_domicilio=True)
    servicio.estado = estado
    if estado in (E.RECHAZADO, E.ENTREGADO):
        servicio.abierto = False
        servicio.cerrado = timezone.now()
    servicio.save(update_fields=['estado','recogido','abierto','cerrado'])
    return _evento(servicio, usuario, enlace_base=enlace_base, nota=nota, foto=foto,
                   latitud=latitud, longitud=longitud)


@transaction.atomic
def resolver_incidencia(*, empresa, pedido_id, usuario, enlace_base):
    pedido = PedidoOnline.objects.select_for_update().get(pk=pedido_id, empresa=empresa)
    servicio = pedido.domicilios.select_for_update().filter(abierto=True, estado=E.INCIDENCIA).first()
    if not servicio:
        raise ValueError('No hay una incidencia abierta.')
    servicio.estado = E.HACIA_CLIENTE if servicio.recogido else E.ACEPTADO
    servicio.save(update_fields=['estado'])
    _evento(servicio, usuario, enlace_base=enlace_base, nota='Incidencia revisada. Se reanuda el servicio.')


# ---------------------------------------------------------------- seguimiento y alertas

PASOS_SEGUIMIENTO = (
    ('listo', 'Pedido listo'),
    ('asignado', 'Domiciliario asignado'),
    ('recogido', 'Pedido recogido'),
    ('en_camino', 'En camino'),
    ('entregado', 'Entregado'),
)
MENSAJES_SEGUIMIENTO = {
    'listo': 'Tu pedido está listo. Estamos asignando un domiciliario.',
    'asignado': 'Ya tienes domiciliario asignado.',
    'recogido': 'El domiciliario ya recogió tu pedido.',
    'en_camino': 'Tu pedido va en camino.',
    'entregado': 'Tu pedido fue entregado.',
}


def seguimiento_publico(pedido):
    """Estado del reparto para la página pública del pedido (None si no aplica).

    Solo expone el primer nombre del domiciliario; nunca notas, fotos ni ubicaciones.
    """
    if pedido.tipo_entrega != PedidoOnline.Entrega.ENVIO or pedido.estado not in (P.LISTO, P.ENVIADO, P.ENTREGADO):
        return None
    if not configuracion_activa(pedido.empresa):
        return None
    ultimo = pedido.domicilios.select_related('domiciliario__usuario').order_by('-creado', '-pk').first()
    vigente = ultimo if ultimo and ultimo.estado not in (E.RECHAZADO, E.CANCELADO, E.REASIGNADO) else None
    entregado = pedido.estado == P.ENTREGADO
    hechos = {
        'listo': True,
        'asignado': vigente is not None or entregado,
        'recogido': bool(vigente and vigente.recogido) or entregado,
        'en_camino': bool(vigente and vigente.estado in (E.HACIA_CLIENTE, E.ENTREGADO)) or entregado,
        'entregado': entregado,
    }
    claves = [c for c, _ in PASOS_SEGUIMIENTO]
    actual = [c for c in claves if hechos[c]][-1]
    nombre = ''
    if vigente:
        nombre = (vigente.domiciliario.usuario.first_name or '').split(' ')[0] or 'Tu domiciliario'
    firma_pin = ''
    if vigente and vigente.abierto and vigente.pin_cifrado:
        firma_pin = ':' + hashlib.sha256(vigente.pin_cifrado.encode('ascii')).hexdigest()[:16]
    return {
        'pasos': [{'clave': c, 'texto': t, 'hecho': hechos[c], 'actual': c == actual} for c, t in PASOS_SEGUIMIENTO],
        'mensaje': MENSAJES_SEGUIMIENTO[actual],
        'incidencia': bool(vigente and vigente.estado == E.INCIDENCIA and not entregado),
        'domiciliario': nombre,
        'entregado_en': vigente.cerrado if vigente and vigente.estado == E.ENTREGADO else None,
        'firma': f'{pedido.estado}:{ultimo.pk if ultimo else 0}:{ultimo.estado if ultimo else ""}{firma_pin}',
        'finalizado': entregado,
        'pin_entrega': _leer_pin(vigente) if vigente and vigente.abierto and vigente.pin_cifrado else '',
    }


def alertas(empresa):
    """Lo que requiere atención del despachador: incidencias abiertas y envíos sin domiciliario."""
    incidencias = list(ServicioDomicilio.objects.filter(
        pedido__empresa=empresa, abierto=True, estado=E.INCIDENCIA,
    ).select_related('pedido', 'domiciliario__usuario').order_by('creado', 'pk')[:20])
    ultimo = ServicioDomicilio.objects.filter(pedido_id=OuterRef('pk')).order_by('-creado', '-pk')
    por_asignar = list(PedidoOnline.objects.filter(
        empresa=empresa, tipo_entrega=PedidoOnline.Entrega.ENVIO, estado=P.LISTO, stock_reservado=True,
    ).filter(~Q(medio_pago=tienda.MEDIO_EN_LINEA) | Q(estado_pago='aprobado')).exclude(
        domicilios__abierto=True,
    ).annotate(ultimo_estado=Subquery(ultimo.values('estado')[:1])).order_by('pk')[:20])
    for pedido in por_asignar:
        pedido.rechazado = pedido.ultimo_estado == E.RECHAZADO
    firma = ','.join([f'i{s.pk}' for s in incidencias] + [f'p{p.pk}{"r" if p.rechazado else ""}' for p in por_asignar])
    return {'incidencias': incidencias, 'por_asignar': por_asignar, 'total': len(incidencias) + len(por_asignar), 'firma': firma}

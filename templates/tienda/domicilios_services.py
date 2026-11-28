"""Lógica de negocio simplificada de Domicilios GLT.

- Cobertura por radio (km) desde la dirección de recogida.
- Asignación con info de pago y pago al domiciliario.
- Avance de estados por el domiciliario (aceptar → recoger → en camino → entregar).
- PIN de 4 dígitos cifrado y notificaciones por correo/WhatsApp.
"""
import base64
import secrets
import unicodedata
from decimal import Decimal, InvalidOperation

from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q
from django.urls import reverse
from django.utils import timezone
from django.utils.crypto import salted_hmac

from . import domicilios_geo as geo
from .domicilios_models import (
    ConfiguracionDomicilios,
    DireccionRecogida,
    Domiciliario,
    EventoDomicilio,
    NotificacionDomicilio,
    OperacionDomicilio,
    ServicioDomicilio,
)
from .models import PedidoOnline, TiendaConfig

E = ServicioDomicilio.Estado

# Transiciones permitidas desde el portal del domiciliario
TRANSICIONES = {
    E.ASIGNADO: (E.ACEPTADO, E.RECHAZADO),
    E.ACEPTADO: (E.RECOGIDO,),
    E.RECOGIDO: (E.EN_CAMINO,),
    E.EN_CAMINO: (E.ENTREGADO,),
}

ESTADOS_CERRADOS = (E.ENTREGADO, E.RECHAZADO, E.CANCELADO)

# Quién recibe avisos
ESTADOS_DESPACHO = (E.RECHAZADO, E.ENTREGADO)
ESTADOS_CLIENTE = (E.ASIGNADO, E.EN_CAMINO, E.ENTREGADO)
ROLES_DESPACHO = ('admin', 'gerente')


def clave(texto):
    normal = unicodedata.normalize('NFKD', texto.casefold())
    return ' '.join(''.join(c for c in normal if not unicodedata.combining(c)).split())


def configuracion_activa(empresa):
    return ConfiguracionDomicilios.objects.filter(empresa=empresa, activo=True).first()


def preparacion(empresa, config=None):
    """Lista de verificación para poder activar el módulo."""
    if config is None:
        config = ConfiguracionDomicilios.objects.filter(empresa=empresa).first()
    tienda_cfg = TiendaConfig.objects.filter(empresa=empresa).first()
    tiene_direccion = bool(
        config and config.pk
        and DireccionRecogida.objects.filter(configuracion=config, activa=True).exists()
    )
    tiene_repartidor = Domiciliario.objects.filter(
        empresa=empresa, activo=True, usuario__is_active=True,
    ).exists()
    return [
        {'clave': 'direccion', 'ok': tiene_direccion, 'texto': 'Al menos una dirección de recogida activa'},
        {'clave': 'radio', 'ok': bool(config and config.radio_km and config.radio_km > 0), 'texto': 'Radio de cobertura definido'},
        {'clave': 'repartidores', 'ok': tiene_repartidor, 'texto': 'Al menos un domiciliario activo'},
        {
            'clave': 'envio',
            'ok': bool(tienda_cfg and tienda_cfg.permite_envio),
            'texto': 'Envío a domicilio habilitado en la configuración de la tienda',
        },
    ]


def validar_entrega(config, datos, direccion_recogida=None):
    """Valida ciudad/dirección/coordenadas y que el punto esté dentro del radio_km.

    `direccion_recogida` es la dirección desde la que se mide el radio.
    Si no se pasa, se usa la principal activa.
    """
    ciudad = datos.get('ciudad_entrega') or ''
    if not ciudad:
        raise ValidationError({'ciudad_entrega': 'Selecciona la ciudad.'})

    if datos.get('tipo_entrega') == PedidoOnline.Entrega.RECOGIDA:
        # Recogida en tienda: no valida cobertura de envío
        return None

    if datos.get('tipo_entrega') != PedidoOnline.Entrega.ENVIO:
        return None

    errores = {}
    if not datos.get('direccion_entrega'):
        errores['direccion_entrega'] = 'Indica la dirección completa.'
    if not datos.get('notas_cliente'):
        errores['notas_cliente'] = 'Indica cómo localizar la dirección de entrega.'

    try:
        latitud = Decimal(str(datos.get('latitud_entrega')))
        longitud = Decimal(str(datos.get('longitud_entrega')))
        coordenadas_validas = (
            latitud.is_finite() and longitud.is_finite()
            and -90 <= latitud <= 90 and -180 <= longitud <= 180
        )
    except (InvalidOperation, TypeError):
        coordenadas_validas = False
        latitud = longitud = None

    if not coordenadas_validas:
        errores['latitud_entrega'] = 'Marca la ubicación de la entrega en el mapa.'
    elif not geo.en_colombia(latitud, longitud):
        errores['latitud_entrega'] = 'La ubicación marcada está fuera de Colombia.'

    # Dirección de recogida de referencia
    if direccion_recogida is None and config and config.pk:
        direccion_recogida = (
            DireccionRecogida.objects.filter(configuracion=config, activa=True, es_principal=True).first()
            or DireccionRecogida.objects.filter(configuracion=config, activa=True).first()
        )

    if direccion_recogida is None:
        errores['ciudad_entrega'] = 'La tienda no tiene una dirección de recogida configurada.'
    elif coordenadas_validas and config and config.radio_km:
        distancia = geo.distancia_km(
            latitud, longitud,
            direccion_recogida.latitud, direccion_recogida.longitud,
        )
        if distancia > float(config.radio_km):
            errores['latitud_entrega'] = (
                f'El punto marcado queda a más de {config.radio_km.normalize():f} km del punto de recogida.'
            )

    if errores:
        raise ValidationError(errores)
    return direccion_recogida


# ---------------------------------------------------------------------------
# PIN de 4 dígitos
# ---------------------------------------------------------------------------

PIN_MAX_INTENTOS = 5


def _cifrado_pin(servicio):
    clave_pin = salted_hmac('tienda.domicilios.pin.v1', str(servicio.token), algorithm='sha256').digest()
    return Fernet(base64.urlsafe_b64encode(clave_pin))


def _leer_pin(servicio):
    if not servicio.pin_cifrado:
        return ''
    try:
        return _cifrado_pin(servicio).decrypt(servicio.pin_cifrado.encode('ascii')).decode('ascii')
    except InvalidToken:
        return ''


def pin_requiere_despacho(servicio):
    return bool(servicio.pin_cifrado and (
        servicio.pin_intentos >= PIN_MAX_INTENTOS or not _leer_pin(servicio)
    ))


def _nuevo_pin(servicio):
    pin = f'{secrets.randbelow(10000):04d}'
    servicio.pin_cifrado = _cifrado_pin(servicio).encrypt(pin.encode('ascii')).decode('ascii')
    servicio.pin_intentos = 0
    return pin


def renovar_pin(*, empresa, pedido_id, usuario, nota):
    with transaction.atomic():
        servicio = (
            ServicioDomicilio.objects.select_for_update()
            .select_related('pedido')
            .get(pedido_id=pedido_id, pedido__empresa=empresa, abierto=True)
        )
        if not servicio.pin_cifrado:
            raise ValueError('Este servicio no exige código de entrega.')
        _nuevo_pin(servicio)
        servicio.save(update_fields=['pin_cifrado', 'pin_intentos'])
        OperacionDomicilio.objects.create(
            empresa=empresa, usuario=usuario, objeto_id=servicio.pk,
            accion='pin_renovado', nota=(nota or '')[:1000],
        )
    return servicio


# ---------------------------------------------------------------------------
# Disponibilidad y candidatos
# ---------------------------------------------------------------------------

def cambiar_disponibilidad(domiciliario, disponible, usuario):
    with transaction.atomic():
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
    return Domiciliario.objects.filter(
        empresa=empresa,
        activo=True,
        disponible=True,
        usuario__is_active=True,
        usuario__role='domiciliario',
        usuario__empresa=empresa,
    ).exclude(
        servicios__abierto=True,
    ).select_related('usuario')


# ---------------------------------------------------------------------------
# Notificaciones
# ---------------------------------------------------------------------------

def plantilla_whatsapp_cliente():
    return getattr(settings, 'DOMICILIOS_WHATSAPP_PLANTILLA_CLIENTE', '')


def _despachadores(empresa):
    return get_user_model().objects.filter(empresa=empresa, is_active=True, role__in=ROLES_DESPACHO)


def _destinatarios(evento, servicio, usuario, enlace_base):
    pedido = servicio.pedido
    destinatarios = []
    conductor = servicio.domiciliario
    correo_rep = conductor.correo_aviso()
    wa_rep = conductor.whatsapp_aviso()
    if usuario.pk != conductor.usuario_id:
        destinatarios.append((
            'repartidor',
            correo_rep,
            wa_rep,
            enlace_base(reverse('tienda:domiciliario_servicio', args=[servicio.token])),
        ))
    if evento.estado in ESTADOS_DESPACHO:
        enlace = enlace_base(reverse('tienda:domicilio_asignacion', args=[pedido.pk]))
        for persona in _despachadores(pedido.empresa).exclude(pk=usuario.pk):
            destinatarios.append(('despachador', persona.email, '', enlace))
    if evento.estado in ESTADOS_CLIENTE and pedido.cliente_email:
        # Solo la primera vez de cada tipo (asignado / en camino / entregado)
        ya = EventoDomicilio.objects.filter(
            servicio__pedido=pedido, estado=evento.estado,
        ).exclude(pk=evento.pk).exists()
        if not ya:
            enlace = enlace_base(reverse('tienda:pedido_seguimiento', args=[pedido.token])) if hasattr(pedido, 'token') else ''
            try:
                enlace = enlace_base(reverse('tienda:seguimiento_pedido', args=[pedido.token]))
            except Exception:
                enlace = ''
            destinatarios.append(('cliente', pedido.cliente_email, pedido.cliente_telefono or '', enlace))
    return destinatarios


def _evento(servicio, usuario, *, enlace_base, nota='', foto=None, latitud=None, longitud=None):
    evento = EventoDomicilio.objects.create(
        servicio=servicio,
        usuario=usuario,
        estado=servicio.estado,
        nota=nota or '',
        latitud=latitud,
        longitud=longitud,
        foto=foto,
    )
    config = ConfiguracionDomicilios.objects.filter(empresa=servicio.pedido.empresa).first()
    ahora = timezone.now()
    for destinatario, correo, telefono, url in _destinatarios(evento, servicio, usuario, enlace_base):
        if config and config.correo and correo:
            NotificacionDomicilio.objects.get_or_create(
                evento=evento, canal='correo', destino=correo,
                defaults={
                    'destinatario': destinatario,
                    'enlace': url or '',
                    'disponible_desde': ahora,
                },
            )
        if config and config.whatsapp and telefono:
            NotificacionDomicilio.objects.get_or_create(
                evento=evento, canal='whatsapp', destino=telefono,
                defaults={
                    'destinatario': destinatario,
                    'enlace': url or '',
                    'disponible_desde': ahora,
                },
            )
    return evento


def _cerrar(servicio, estado, usuario, enlace_base, nota=''):
    servicio.estado = estado
    servicio.abierto = False
    servicio.cerrado = timezone.now()
    servicio.save(update_fields=['estado', 'abierto', 'cerrado'])
    return _evento(servicio, usuario, enlace_base=enlace_base, nota=nota)


# ---------------------------------------------------------------------------
# Asignación y avance
# ---------------------------------------------------------------------------

def _estado_pago_desde_pedido(pedido):
    """Deriva si el cliente ya pagó o es contraentrega."""
    if pedido.medio_pago == 'en_linea' and pedido.estado_pago == 'aprobado':
        return ServicioDomicilio.EstadoPagoCliente.YA_PAGADO, Decimal('0')
    # Manual / contraentrega: el domiciliario recauda el total del pedido
    total = getattr(pedido, 'total', None)
    if total is None:
        total = sum((i.subtotal for i in pedido.items.all()), Decimal('0'))
    return ServicioDomicilio.EstadoPagoCliente.CONTRAENTREGA, Decimal(total)


def asignar(*, empresa, pedido_id, domiciliario_id, usuario, enlace_base,
            direccion_recogida_id=None, pago_domiciliario=0):
    """Asigna (o reasigna) un domiciliario a un pedido listo para entregar."""
    with transaction.atomic():
        pedido = PedidoOnline.objects.select_for_update().get(
            pk=pedido_id, empresa=empresa, tipo_entrega=PedidoOnline.Entrega.ENVIO,
        )
        if pedido.estado != PedidoOnline.Estado.LISTO:
            raise ValueError('El pedido debe estar en "Listo para entregar".')
        if pedido.medio_pago == 'en_linea' and pedido.estado_pago != 'aprobado':
            raise ValueError('El pago en línea aún no está aprobado.')

        config = ConfiguracionDomicilios.objects.get(empresa=empresa, activo=True)
        domiciliario = Domiciliario.objects.select_for_update().get(
            pk=domiciliario_id, empresa=empresa, activo=True, disponible=True,
        )
        if ServicioDomicilio.objects.filter(domiciliario=domiciliario, abierto=True).exists():
            raise ValueError('Ese domiciliario ya tiene un servicio abierto.')

        # Dirección de recogida
        if direccion_recogida_id:
            recogida = DireccionRecogida.objects.get(
                pk=direccion_recogida_id, configuracion=config, activa=True,
            )
        else:
            recogida = (
                DireccionRecogida.objects.filter(configuracion=config, activa=True, es_principal=True).first()
                or DireccionRecogida.objects.filter(configuracion=config, activa=True).first()
            )
        if recogida is None:
            raise ValueError('No hay una dirección de recogida activa.')

        # Cerrar servicio abierto previo del mismo pedido (reasignación)
        previo = ServicioDomicilio.objects.select_for_update().filter(pedido=pedido, abierto=True).first()
        if previo:
            _cerrar(previo, E.CANCELADO if previo.estado == E.ASIGNADO else E.CANCELADO,
                    usuario, enlace_base, nota='Reasignado a otro domiciliario')

        estado_pago, valor_recaudar = _estado_pago_desde_pedido(pedido)
        destino = pedido.direccion_entrega
        if pedido.barrio_entrega:
            destino = f'{destino}, {pedido.barrio_entrega}'
        if pedido.ciudad_entrega:
            destino = f'{destino}, {pedido.ciudad_entrega}'

        servicio = ServicioDomicilio(
            pedido=pedido,
            domiciliario=domiciliario,
            direccion_recogida=recogida,
            estado=E.ASIGNADO,
            abierto=True,
            estado_pago_cliente=estado_pago,
            valor_recaudar=valor_recaudar,
            pago_domiciliario=Decimal(pago_domiciliario or 0),
            origen_texto=f'{recogida.nombre} · {recogida.direccion}, {recogida.ciudad}',
            destino_texto=destino,
            destino_latitud=pedido.latitud_entrega,
            destino_longitud=pedido.longitud_entrega,
        )
        if config.exigir_pin_entrega:
            _nuevo_pin(servicio)
        servicio.save()

        _evento(servicio, usuario, enlace_base=enlace_base, nota='Asignado')
        OperacionDomicilio.objects.create(
            empresa=empresa, usuario=usuario, objeto_id=servicio.pk, accion='asignar',
        )
    return servicio


def cancelar(*, empresa, pedido_id, usuario, enlace_base):
    with transaction.atomic():
        servicio = (
            ServicioDomicilio.objects.select_for_update()
            .select_related('pedido')
            .get(pedido_id=pedido_id, pedido__empresa=empresa, abierto=True)
        )
        if servicio.estado in (E.RECOGIDO, E.EN_CAMINO, E.ENTREGADO):
            raise ValueError('No se puede cancelar: el pedido ya fue recogido.')
        _cerrar(servicio, E.CANCELADO, usuario, enlace_base, nota='Cancelado por despacho')
        OperacionDomicilio.objects.create(
            empresa=empresa, usuario=usuario, objeto_id=servicio.pk, accion='cancelar',
        )
    return servicio


def avanzar(*, domiciliario, token, estado, usuario, enlace_base,
            nota='', foto=None, latitud=None, longitud=None, pin=''):
    return _avanzar(
        domiciliario, token, estado, usuario, enlace_base,
        nota, foto, latitud, longitud, pin,
    )


def _avanzar(domiciliario, token, estado, usuario, enlace_base, nota, foto, latitud, longitud, pin):
    with transaction.atomic():
        servicio = (
            ServicioDomicilio.objects.select_for_update()
            .select_related('pedido', 'domiciliario')
            .get(token=token, domiciliario=domiciliario, abierto=True)
        )
        permitidos = TRANSICIONES.get(servicio.estado, ())
        if estado not in permitidos:
            raise ValueError('Esa acción no está permitida en el estado actual.')

        if estado == E.ENTREGADO:
            if not foto:
                raise ValueError('Debes adjuntar una foto de la entrega.')
            if latitud is None or longitud is None:
                raise ValueError('Debes registrar la ubicación de la entrega.')
            if servicio.pin_cifrado:
                esperado = _leer_pin(servicio)
                if not esperado:
                    raise ValueError('El código está bloqueado. Pide a despacho que emita uno nuevo.')
                if (pin or '').strip() != esperado:
                    servicio.pin_intentos += 1
                    servicio.save(update_fields=['pin_intentos'])
                    restantes = PIN_MAX_INTENTOS - servicio.pin_intentos
                    if restantes <= 0:
                        raise ValueError('Código incorrecto. Se agotaron los intentos; pide un código nuevo a despacho.')
                    raise ValueError(f'Código incorrecto. Te quedan {restantes} intento(s).')

        if estado == E.RECHAZADO and not (nota or '').strip():
            raise ValueError('Indica el motivo del rechazo.')

        servicio.estado = estado
        campos = ['estado']
        if estado in ESTADOS_CERRADOS:
            servicio.abierto = False
            servicio.cerrado = timezone.now()
            campos.extend(['abierto', 'cerrado'])
        servicio.save(update_fields=campos)

        # Sincronizar estado del pedido online
        pedido = servicio.pedido
        if estado == E.RECOGIDO and pedido.estado == PedidoOnline.Estado.LISTO:
            pedido.estado = PedidoOnline.Estado.ENVIADO
            pedido.save(update_fields=['estado', 'fecha_actualizacion'])
        elif estado == E.ENTREGADO:
            pedido.estado = PedidoOnline.Estado.ENTREGADO
            pedido.save(update_fields=['estado', 'fecha_actualizacion'])

        _evento(
            servicio, usuario, enlace_base=enlace_base,
            nota=nota or '', foto=foto, latitud=latitud, longitud=longitud,
        )
    return servicio


def alertas(empresa):
    """Servicios que requieren atención en el panel."""
    abiertos = ServicioDomicilio.objects.filter(
        pedido__empresa=empresa, abierto=True,
    ).select_related('pedido', 'domiciliario__usuario')
    listos_sin = PedidoOnline.objects.filter(
        empresa=empresa,
        tipo_entrega=PedidoOnline.Entrega.ENVIO,
        estado=PedidoOnline.Estado.LISTO,
    ).exclude(domicilios__abierto=True)
    return {
        'sin_domiciliario': list(listos_sin[:20]),
        'asignados': list(abiertos.filter(estado=E.ASIGNADO)[:20]),
        'en_curso': list(abiertos.exclude(estado=E.ASIGNADO)[:20]),
    }


def seguimiento_publico(pedido):
    """Datos seguros para la página de seguimiento del cliente."""
    servicio = (
        pedido.domicilios.filter(abierto=True).select_related('domiciliario__usuario').first()
        or pedido.domicilios.order_by('-creado').select_related('domiciliario__usuario').first()
    )
    if not servicio:
        return None
    nombre = servicio.domiciliario.usuario.first_name or 'Domiciliario'
    pasos = [
        {'clave': 'listo', 'texto': 'Pedido listo', 'ok': True},
        {'clave': 'asignado', 'texto': 'Domiciliario asignado', 'ok': servicio.estado != E.ASIGNADO or True},
        {'clave': 'recogido', 'texto': 'Pedido recogido', 'ok': servicio.estado in (E.RECOGIDO, E.EN_CAMINO, E.ENTREGADO)},
        {'clave': 'en_camino', 'texto': 'En camino', 'ok': servicio.estado in (E.EN_CAMINO, E.ENTREGADO)},
        {'clave': 'entregado', 'texto': 'Entregado', 'ok': servicio.estado == E.ENTREGADO},
    ]
    pin = _leer_pin(servicio) if servicio.abierto and servicio.pin_cifrado else ''
    return {
        'servicio': servicio,
        'nombre_domiciliario': nombre,
        'pasos': pasos,
        'pin': pin,
        'estado': servicio.get_estado_display(),
    }

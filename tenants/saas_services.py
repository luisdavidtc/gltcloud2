from ipaddress import ip_address

from django.conf import settings

from django.db import transaction
from django.utils import timezone

from platform_admin.models import RegistroAuditoria

from .models import Empresa, Licencia, SolicitudServicio


def licencia_de(empresa):
    if empresa:
        return Licencia.objects.filter(empresa=empresa).first()
    return None


def auditar(request, recurso, accion, anterior=None, nuevo=None):
    datos = nuevo.copy() if nuevo else {}
    ip = request.META.get('REMOTE_ADDR')
    if ip:
        try:
            datos['ip'] = str(ip_address(ip))
        except ValueError:
            pass
    RegistroAuditoria.objects.create(
        empresa=recurso.empresa, usuario=request.user, modelo=recurso._meta.label,
        objeto_id=str(recurso.pk), accion=accion, valor_anterior=anterior, valor_nuevo=datos,
    )


def ficha(licencia):
    return {'tipo': licencia.tipo, 'estado': licencia.estado,
            'vence': licencia.vence.isoformat() if licencia.vence else None, 'dias_gracia': licencia.dias_gracia}


@transaction.atomic
def gestionar_licencia(request, empresa, datos):
    Empresa.objects.select_for_update().get(pk=empresa.pk)
    licencia = licencia_de(empresa)
    anterior = ficha(licencia) if licencia else None
    accion = datos['accion']
    if accion == 'emitir':
        if licencia:
            raise ValueError('Ya existe una licencia para esta empresa.')
        licencia = Licencia(empresa=empresa, tipo=datos['tipo'])
    elif not licencia:
        raise ValueError('Emite la licencia primero.')
    elif licencia.estado == Licencia.Estado.REVOCADA:
        raise ValueError('La licencia está revocada.')
    if accion in ('emitir', 'renovar'):
        vence = datos.get('vence')
        if licencia.tipo == Licencia.Tipo.PERPETUA and (vence or accion == 'renovar'):
            raise ValueError('Una licencia perpetua no se renueva ni tiene vencimiento.')
        if licencia.tipo != Licencia.Tipo.PERPETUA and (not vence or vence <= timezone.now()):
            raise ValueError('Indica una fecha de vencimiento futura.')
        if accion == 'renovar' and licencia.vence and vence <= licencia.vence:
            raise ValueError('La renovación debe ampliar el vencimiento actual.')
        licencia.vence = vence
        licencia.dias_gracia = datos['dias_gracia'] or 0
        licencia.condiciones = datos['condiciones']
        if accion == 'renovar':
            licencia.estado = Licencia.Estado.ACTIVA
            licencia.activada = licencia.activada or timezone.now()
    elif accion == 'activar':
        if licencia.vence and licencia.vence <= timezone.now():
            raise ValueError('Renueva esta licencia antes de activarla.')
        licencia.activada = licencia.activada or timezone.now()
        licencia.estado = Licencia.Estado.ACTIVA
    elif accion == 'suspender':
        licencia.estado = Licencia.Estado.SUSPENDIDA
    elif accion == 'revocar':
        licencia.estado = Licencia.Estado.REVOCADA
    licencia.save()
    auditar(request, licencia, f'Licencia · {accion}', anterior, ficha(licencia))
    return licencia


@transaction.atomic
def responder(request, pk, datos):
    solicitud = SolicitudServicio.objects.select_for_update().get(pk=pk)
    anterior = {'estado': solicitud.estado, 'respuesta': solicitud.respuesta}
    if solicitud.estado in (SolicitudServicio.Estado.ATENDIDA, SolicitudServicio.Estado.RECHAZADA):
        raise ValueError('Esta solicitud ya se cerró.')
    solicitud.estado = datos['estado']
    solicitud.respuesta = datos['respuesta']
    solicitud.save(update_fields=('estado', 'respuesta', 'actualizada'))
    auditar(request, solicitud, 'Respondió solicitud de servicio', anterior, datos)


def dias_aviso(empresa):
    if empresa.dias_aviso_licencia is not None:
        return empresa.dias_aviso_licencia, 'Local activo'
    if empresa.empresa_principal_id:
        valor = Empresa.objects.filter(pk=empresa.empresa_principal_id).values_list('dias_aviso_licencia', flat=True).first()
        if valor is not None:
            return valor, 'Empresa matriz'
    return settings.SAAS_DIAS_AVISO_LICENCIA, 'Plataforma'


def mostrar_aviso(empresa, licencia):
    if not licencia.vence or licencia.estado_actual not in (Licencia.Estado.ACTIVA, Licencia.Estado.PRUEBA):
        return False
    dias, _ = dias_aviso(empresa)
    return 0 < (licencia.vence - timezone.now()).total_seconds() <= dias * 86400


def usuarios_locales(empresa, suscripcion):
    """Usuarios activos cuya empresa de origen es el local."""
    from django.contrib.auth import get_user_model

    condiciones = suscripcion.condiciones_contratadas if suscripcion else {}
    return (
        get_user_model().objects.filter(empresa=empresa, is_active=True, is_superuser=False).count(),
        empresa.limite_usuarios if empresa.limite_usuarios is not None else condiciones.get('max_usuarios'),
    )


@transaction.atomic
def guardar_usuario_local(usuario):
    """Serializa altas y reactivaciones con el mismo bloqueo de empresa."""
    if not usuario.empresa_id:
        usuario.save()
        return
    empresa = Empresa.objects.select_for_update().get(pk=usuario.empresa_id)
    if usuario.is_active and (empresa.limite_usuarios is not None or licencia_de(empresa)):
        ya_activo = usuario.pk and type(usuario).objects.filter(pk=usuario.pk, is_active=True).exists()
        if not ya_activo:
            usados, limite = usuarios_locales(empresa, empresa.suscripciones.first())
            if limite is not None and usados >= limite:
                raise ValueError('Alcanzaste el límite de usuarios activos. Solicita una ampliación desde Plan contratado.')
    usuario.save()

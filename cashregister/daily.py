"""Única política de vigencia diaria, zona horaria y autorización de caja.

Los bloqueos deben mantenerse dentro de la transacción que escribe. El
middleware detecta vencimientos antes de la transacción de la operación;
los servicios y modelos vuelven a validar para evitar TOCTOU.
"""
import logging
from datetime import datetime, time
from zoneinfo import ZoneInfo

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

logger = logging.getLogger('cashregister.cierre')

MENSAJE_CAJA_CERRADA = 'CAJA CERRADA. Debes realizar una nueva apertura para el día de operación actual.'
MENSAJE_FUERA_DE_HORARIO = (
    'La caja del día ya cerró ({hora}). Podrás abrir una nueva caja a partir de las 00:00 del día siguiente.'
)
# Texto del motivo para sesiones cerradas por el cierre diario automático
# (el horario sale de settings.CAJA_HORA_CIERRE_AUTOMATICO, ver hora_cierre()).
MOTIVO_AUTOMATICO_PREFIJO = 'Cierre automático diario'
# Valor histórico: sesiones cerradas antes del corte de las 23:59 lo conservan.
MOTIVO_AUTOMATICO = 'Cierre automático por cambio de día'
ORIGEN_TAREA = 'tarea programada del servidor'
ORIGEN_OPERACION = 'detectado al operar (respaldo)'


def zona_empresa(empresa):
    return ZoneInfo(empresa.zona_horaria or 'America/Bogota')


def fecha_operacion(empresa, instante=None):
    return timezone.localtime(instante or timezone.now(), zona_empresa(empresa)).date()


def hora_cierre():
    """Hora local (zona de la empresa) a partir de la cual la caja del día
    deja de operar y se cierra automáticamente. Configurable con
    settings.CAJA_HORA_CIERRE_AUTOMATICO = 'HH:MM' (por defecto '23:59')."""
    valor = getattr(settings, 'CAJA_HORA_CIERRE_AUTOMATICO', '23:59')
    try:
        return datetime.strptime(str(valor), '%H:%M').time()
    except ValueError as error:
        raise ImproperlyConfigured(
            f"CAJA_HORA_CIERRE_AUTOMATICO debe tener el formato 'HH:MM' (recibido: {valor!r})."
        ) from error


def motivo_automatico():
    return f'{MOTIVO_AUTOMATICO_PREFIJO} {hora_cierre():%H:%M}'


def fin_jornada(sesion):
    """Instante límite de operación de la sesión: la hora de cierre del
    día de operación (23:59 por defecto) en la zona horaria de su empresa."""
    corte = hora_cierre()
    if sesion.caja_id and sesion.caja.cierre_a_las:
        corte = min(corte, sesion.caja.cierre_a_las)
    return timezone.make_aware(
        datetime.combine(sesion.business_date, corte),
        zona_empresa(sesion.empresa),
    )


def caja_en_horario(empresa, instante=None):
    """True mientras no se haya llegado a la hora de cierre del día local."""
    local = timezone.localtime(instante or timezone.now(), zona_empresa(empresa))
    return local.time() < hora_cierre()


def sesion_vigente(sesion, instante=None):
    """Sesión abierta, del día de operación actual y antes del corte diario."""
    from .models import CashSession
    instante = instante or timezone.now()
    return (
        sesion.estado == CashSession.Estado.ABIERTA
        and sesion.business_date == fecha_operacion(sesion.empresa, instante)
        and instante < fin_jornada(sesion)
    )


def _filtro_vencidas(empresa, instante):
    """Q de sesiones abiertas cuyo corte ya pasó, según el reloj local de la empresa."""
    local = timezone.localtime(instante, zona_empresa(empresa))
    filtro = Q(business_date__lt=local.date())
    if local.time() >= hora_cierre():
        filtro |= Q(business_date=local.date())
    else:
        filtro |= Q(business_date=local.date(), caja__cierre_a_las__lte=local.time())
    return filtro


def autorizar_usuario(usuario, empresa, roles=None):
    if empresa is None or not getattr(usuario, 'is_authenticated', False) or not usuario.is_active:
        raise ValueError('Se requiere un usuario autenticado y una empresa activa.')
    if not usuario.is_superuser and not usuario.empresas_accesibles.filter(pk=empresa.pk).exists():
        raise ValueError('No tienes acceso a esta empresa.')
    if roles and not usuario.is_superuser and usuario.rol_en(empresa) not in roles:
        raise ValueError('No tienes permisos para realizar esta operación de caja.')
    from platform_admin.models import EmpresaModulo
    if not EmpresaModulo.objects.filter(empresa=empresa, modulo__codigo='caja', activo=True).exists():
        raise ValueError('El módulo Caja no está activo para esta empresa.')


def expirar_sesiones(empresa, usuario=None, *, origen=ORIGEN_OPERACION):
    """Cierre lógico idempotente de las sesiones abiertas cuyo corte ya pasó.

    Es el ÚNICO punto que cierra automáticamente. Lo invoca la tarea
    programada del servidor (`manage.py cerrar_cajas_vencidas`, camino
    principal) y, como respaldo, el middleware y las validaciones de
    escritura (si el cron falló o el servidor estuvo apagado).

    No modifica movimientos ni inventa conteos físicos:
    - fecha_cierre: límite efectivo de operación (23:59 del día de operación).
    - cierre_automatico_detectado_en: instante real en que se ejecutó el cierre.
    - efectivo_contado / diferencia / cierre_denominaciones: quedan vacíos
      (arqueo físico pendiente, ver CashSession.arqueo_pendiente).
    Cada sesión se cierra en su propia transacción, con la fila bloqueada
    (select_for_update) y reverificada, de modo que dos ejecuciones
    simultáneas o una venta concurrente nunca produzcan cierres duplicados.
    Devuelve la lista de sesiones cerradas en esta llamada.
    """
    from .models import CashSession
    if empresa is None:
        return []
    instante = timezone.now()
    candidatas = CashSession.objects.filter(
        _filtro_vencidas(empresa, instante), empresa=empresa, estado=CashSession.Estado.ABIERTA,
    )
    if usuario is not None:
        candidatas = candidatas.filter(usuario=usuario)
    cerradas = []
    for pk in list(candidatas.values_list('pk', flat=True)):
        sesion = cerrar_sesion_automaticamente(pk, empresa, origen=origen)
        if sesion is not None:
            cerradas.append(sesion)
    return cerradas


def cerrar_sesion_automaticamente(pk, empresa, *, origen=ORIGEN_OPERACION):
    """Cierra UNA sesión vencida. Devuelve la sesión cerrada o None si otra
    ejecución ya la cerró, si no está vencida o si no pertenece a la empresa."""
    from .models import CashSession
    from .services import calcular_resumen_movimientos
    with transaction.atomic():
        sesion = (
            CashSession.objects.select_for_update()
            .filter(pk=pk, empresa=empresa, estado=CashSession.Estado.ABIERTA)
            .first()
        )
        if sesion is None:
            return None  # ya cerrada por otra ejecución (idempotencia)
        instante = timezone.now()
        if sesion.business_date == fecha_operacion(empresa, instante) and instante < fin_jornada(sesion):
            return None  # aún dentro de su jornada
        resumen, _movimientos = calcular_resumen_movimientos(sesion)
        sesion.fecha_cierre = fin_jornada(sesion)
        motivo = f'{MOTIVO_AUTOMATICO_PREFIJO} {sesion.fecha_cierre:%H:%M}'
        sesion.cierre_automatico_detectado_en = instante
        sesion.saldo_final = resumen['saldo_actual']
        sesion.efectivo_esperado = resumen['saldo_actual']
        sesion.cierre_automatico = True
        sesion.motivo_cierre = motivo
        sesion.estado = CashSession.Estado.CERRADA
        sesion._history_user = None  # acción del sistema, no conteo de un usuario
        sesion._change_reason = f'{motivo} ({origen})'[:100]
        sesion.save(update_fields=[
            'fecha_cierre', 'cierre_automatico_detectado_en', 'saldo_final',
            'efectivo_esperado', 'cierre_automatico', 'motivo_cierre', 'estado',
        ])
        from .notificaciones import notificar_cierre

        transaction.on_commit(lambda: notificar_cierre(sesion.pk), robust=True)
        logger.info(
            'Caja %s cerrada automáticamente (empresa=%s, usuario=%s, saldo esperado=%s, origen=%s)',
            sesion.numero, empresa.pk, sesion.usuario_id, sesion.efectivo_esperado, origen,
        )
        return sesion


def validar_sesion_actual(sesion, usuario, empresa, *, roles=None, permitir_admin=False):
    """Devuelve la fila BLOQUEADA; requiere transaction.atomic en el llamador."""
    from .models import CashSession
    autorizar_usuario(usuario, empresa, roles)
    if sesion is None or sesion.empresa_id != empresa.pk:
        raise ValueError(MENSAJE_CAJA_CERRADA)
    if not transaction.get_connection().in_atomic_block:
        raise RuntimeError('La validación de escritura de caja requiere transaction.atomic().')
    actual = CashSession.objects.select_for_update().get(pk=sesion.pk, empresa=empresa)
    propio = actual.usuario_id == usuario.pk
    administrador = permitir_admin and (usuario.is_superuser or usuario.rol_en(empresa) == 'admin')
    if not propio and not administrador:
        raise ValueError('Solo puedes operar en tu propia caja.')
    if propio and actual.caja_id and not actual.caja.permite(usuario):
        raise ValueError('El usuario no está autorizado para operar esta caja.')
    if not sesion_vigente(actual):
        # Si la transacción del llamador revierte, la sesión sigue inactiva
        # por fecha/hora; la tarea programada o la próxima consulta persiste
        # su cierre.
        expirar_sesiones(empresa, actual.usuario)
        raise ValueError(MENSAJE_CAJA_CERRADA)
    return actual


def validar_sesion_venta(sesion, usuario, empresa, venta):
    """Valida la sesión de una venta estándar o de una cuenta de salón."""
    cobro_salon = bool(
        getattr(venta, '_cobro_cuenta', False)
        or (getattr(venta, 'pk', None) and hasattr(venta, 'lineas_salon') and venta.lineas_salon.exists())
    )
    if cobro_salon:
        if sesion is None:
            raise ValueError('El usuario no está autorizado para operar esta caja.')
        if sesion.caja_id:
            if not sesion.caja.permite(usuario):
                raise ValueError('El usuario no está autorizado para operar esta caja.')
            return validar_sesion_actual(sesion, sesion.usuario, empresa)
        if sesion.usuario_id != usuario.pk:
            raise ValueError('Solo quien abrió la caja puede cobrar desde esta sesión.')
        return validar_sesion_actual(sesion, usuario, empresa)
    return validar_sesion_actual(sesion, usuario, empresa, roles=('admin', 'vendedor', 'cajero', 'tecnico'))

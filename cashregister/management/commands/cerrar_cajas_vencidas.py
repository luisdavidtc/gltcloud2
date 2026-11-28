"""Cierre diario obligatorio de caja (tarea programada del servidor).

Cierra todas las sesiones de caja abiertas cuyo corte diario (23:59 en la
zona horaria de cada empresa, ver settings.CAJA_HORA_CIERRE_AUTOMATICO) ya
pasó. Es seguro ejecutarlo tantas veces como se quiera: solo actúa sobre
sesiones abiertas y vencidas, cada una en su propia transacción con la fila
bloqueada, así que no genera cierres duplicados ni compite con ventas
simultáneas. Programarlo cada minuto (cron / Programador de tareas) ver
CIERRE_AUTOMATICO_CAJA.md.

Uso:
    python manage.py cerrar_cajas_vencidas
    python manage.py cerrar_cajas_vencidas --dry-run
    python manage.py cerrar_cajas_vencidas --empresa 3
"""
import logging

from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from cashregister.daily import (
    ORIGEN_TAREA, _filtro_vencidas, cerrar_sesion_automaticamente, fecha_operacion, hora_cierre,
)
from cashregister.models import CashSession
from tenants.models import Empresa

logger = logging.getLogger('cashregister.cierre')


class Command(BaseCommand):
    help = 'Cierra automáticamente las cajas abiertas cuyo corte diario (23:59 por defecto) ya pasó.'

    def add_arguments(self, parser):
        parser.add_argument('--dry-run', action='store_true', help='Solo lista lo que cerraría; no modifica nada.')
        parser.add_argument('--empresa', type=int, help='Limita la ejecución a una empresa (id).')

    def handle(self, *args, dry_run=False, empresa=None, **options):
        ahora = timezone.now()
        empresas = Empresa.objects.filter(
            sesiones_caja__estado=CashSession.Estado.ABIERTA,
        ).distinct().order_by('pk')
        if empresa is not None:
            empresas = empresas.filter(pk=empresa)
            if not empresas.exists() and not Empresa.objects.filter(pk=empresa).exists():
                raise CommandError(f'No existe la empresa {empresa}.')

        cerradas, errores, pendientes = 0, 0, 0
        for emp in empresas:
            vencidas = CashSession.objects.filter(
                _filtro_vencidas(emp, ahora), empresa=emp, estado=CashSession.Estado.ABIERTA,
            ).order_by('pk')
            for sesion in vencidas:
                if dry_run:
                    pendientes += 1
                    self.stdout.write(f'[dry-run] cerraría {sesion.numero} (empresa {emp.pk}, día {sesion.business_date})')
                    continue
                try:
                    cerrada = cerrar_sesion_automaticamente(sesion.pk, emp, origen=ORIGEN_TAREA)
                except Exception:  # noqa: BLE001 — una caja con error no debe frenar las demás
                    errores += 1
                    logger.exception('No se pudo cerrar automáticamente la caja %s', sesion.numero)
                    self.stderr.write(self.style.ERROR(f'ERROR cerrando {sesion.numero}; ver log.'))
                    continue
                if cerrada is None:
                    continue  # otra ejecución (o el respaldo del middleware) ya la cerró
                cerradas += 1
                self.stdout.write(
                    f'Cerrada {cerrada.numero} (empresa {emp.pk}, día {cerrada.business_date}): '
                    f'efectivo esperado {cerrada.efectivo_esperado}; '
                    f'{cerrada.movimientos.count()} movimientos, {cerrada.ventas_del_periodo().count()} ventas; '
                    f'arqueo físico PENDIENTE.'
                )

        if dry_run:
            self.stdout.write(f'Dry-run: {pendientes} caja(s) por cerrar (corte {hora_cierre():%H:%M}).')
        else:
            self.stdout.write(self.style.SUCCESS(f'Cierre automático: {cerradas} caja(s) cerrada(s), {errores} error(es).'))
        if errores:
            raise CommandError(f'{errores} caja(s) no se pudieron cerrar.')

"""Notifica la apertura y el resumen del cierre de caja a los propietarios."""

import os

from django.conf import settings
from django.core.mail import EmailMessage, get_connection
from django.core.validators import validate_email
from django.utils import timezone

from cotizaciones.gmail import enviar_gmail, gmail_seleccionado

from .models import CashSession

def _moneda(valor):
    return '$' + f'{valor:,.2f}'.replace(',', '_').replace('.', ',').replace('_', '.')


def _correo(destino, asunto, cuerpo):
    validate_email(destino)
    if gmail_seleccionado():
        correo = EmailMessage(asunto, cuerpo, os.getenv('COTIZACIONES_FROM_EMAIL', '').strip() or None, [destino])
        enviar_gmail(correo)
        return
    if settings.EMAIL_BACKEND in (
        'django.core.mail.backends.console.EmailBackend',
        'django.core.mail.backends.dummy.EmailBackend',
        'django.core.mail.backends.filebased.EmailBackend',
    ):
        raise RuntimeError('Falta configurar un transporte real de correo.')
    correo = EmailMessage(asunto, cuerpo, to=[destino], connection=get_connection(timeout=12))
    if correo.send() != 1:
        raise RuntimeError('El transporte de correo no aceptó el aviso.')


def notificar_apertura(sesion_id):
    from company.notificaciones_operativas import avisar_dueno

    sesion = CashSession.objects.select_related('empresa', 'caja').get(pk=sesion_id)
    caja = sesion.caja.nombre if sesion.caja else sesion.numero
    fecha = timezone.localtime(sesion.fecha_apertura).strftime('%d/%m/%Y %H:%M')
    avisar_dueno(
        sesion.empresa, 'apertura_caja', f'Apertura de caja {sesion.numero}',
        f'{caja} · {fecha} · Base inicial: {_moneda(sesion.saldo_inicial)}',
        prefijo_plantilla='WHATSAPP_CLOUD_CASH_OPEN',
    )


def notificar_cierre(sesion_id):
    from company.notificaciones_operativas import avisar_dueno
    from .services import calcular_ventas_por_metodo

    sesion = CashSession.objects.select_related('empresa', 'caja').get(
        pk=sesion_id, estado=CashSession.Estado.CERRADA,
    )
    empresa = sesion.empresa
    filas, total = calcular_ventas_por_metodo(sesion)
    fecha = timezone.localtime(sesion.fecha_cierre).strftime('%d/%m/%Y %H:%M')
    caja = sesion.caja.nombre if sesion.caja else sesion.numero
    cierre = f'{empresa.nombre_comercial} · {caja} · {fecha}'
    detalle = [f"{fila['metodo_pago_display']}: {_moneda(fila['total'])}" for fila in filas]
    asunto = f'Cierre de caja {sesion.numero} · {empresa.nombre_comercial}'
    resumen = '\n'.join([cierre, f'Total de ventas: {_moneda(total)}', *(detalle or ['Sin ventas.'])])
    avisar_dueno(
        empresa, 'cierre_caja', asunto, resumen,
        prefijo_plantilla='WHATSAPP_CLOUD_CASH_CLOSE',
        parametros=(cierre, _moneda(total), ' · '.join(detalle) or 'Sin ventas.'),
    )

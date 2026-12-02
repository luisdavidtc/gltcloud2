"""Envía el resumen de una caja cerrada a sus administradores propietarios."""

import logging
import os

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.mail import EmailMessage, get_connection
from django.core.validators import validate_email
from django.utils import timezone

from cotizaciones.gmail import enviar_gmail, gmail_seleccionado
from sales import whatsapp
from sales.documentos import normalizar_telefono

from .models import CashSession

logger = logging.getLogger(__name__)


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


def notificar_cierre(sesion_id):
    from .services import calcular_ventas_por_metodo

    sesion = CashSession.objects.select_related('empresa', 'caja').get(
        pk=sesion_id, estado=CashSession.Estado.CERRADA,
    )
    empresa = sesion.empresa
    usuarios = get_user_model().objects
    duenos = usuarios.filter(empresa=empresa, role='admin', es_dueno=True, is_active=True)
    if empresa.empresa_principal_id and not duenos.exists():
        duenos = usuarios.filter(empresa_id=empresa.empresa_principal_id, role='admin', es_dueno=True, is_active=True)

    filas, total = calcular_ventas_por_metodo(sesion)
    fecha = timezone.localtime(sesion.fecha_cierre).strftime('%d/%m/%Y %H:%M')
    caja = sesion.caja.nombre if sesion.caja else sesion.numero
    cierre = f'{empresa.nombre_comercial} · {caja} · {fecha}'
    detalle = [f"{fila['metodo_pago_display']}: {_moneda(fila['total'])}" for fila in filas]
    asunto = f'Cierre de caja {sesion.numero} · {empresa.nombre_comercial}'
    cuerpo = '\n'.join([cierre, f'Total de ventas: {_moneda(total)}', *(detalle or ['Sin ventas.'])])
    plantilla = os.getenv('WHATSAPP_CLOUD_CASH_CLOSE_TEMPLATE', '').strip()
    idioma = os.getenv('WHATSAPP_CLOUD_CASH_CLOSE_LANGUAGE', 'es_CO').strip()

    contactos = list(duenos.values_list('email', 'telefono'))
    correos = dict.fromkeys(email.strip().casefold() for email, _ in contactos if email.strip())
    telefonos = dict.fromkeys(filter(None, (normalizar_telefono(telefono) for _, telefono in contactos)))
    for correo in correos:
        try:
            _correo(correo, asunto, cuerpo)
        except Exception as exc:
            logger.warning('Cierre %s: falló correo (%s)', sesion_id, type(exc).__name__)
    if plantilla and whatsapp.disponible():
        for telefono in telefonos:
            try:
                whatsapp.enviar_plantilla_texto(
                    telefono, plantilla, idioma, (cierre, _moneda(total), ' · '.join(detalle) or 'Sin ventas.'),
                )
            except Exception as exc:
                logger.warning('Cierre %s: falló WhatsApp (%s)', sesion_id, type(exc).__name__)

"""Acciones sobre una venta ya registrada: descargar PDF, enviarla por correo y
compartirla por WhatsApp. Ninguna modifica la venta; cada envío deja un
`EnvioVenta` (quién, a dónde, resultado) y los fallidos se pueden reintentar."""

import logging
import os
from smtplib import SMTPServerDisconnected

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.mail import EmailMessage, get_connection
from django.core.validators import validate_email
from django.core.exceptions import ValidationError
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect
from django.views.decorators.http import require_POST

from accounts.decorators import role_required
from company.utils import obtener_configuracion_empresa
from cotizaciones.gmail import ErrorGmail, enviar_gmail, gmail_seleccionado
from .tenant_utils import obtener_empresa_actual

from . import documentos, whatsapp
from .models import EnvioVenta, Sale

logger = logging.getLogger(__name__)
ROLES_VENTAS = ('admin', 'vendedor')


def _venta(request, pk):
    return get_object_or_404(
        Sale.objects.exclude(estado=Sale.Estado.APERTURA).select_related('cliente', 'vendedor', 'empresa'),
        pk=pk, empresa=obtener_empresa_actual(request))


def _volver(venta):
    return redirect('sales:sale_detail', pk=venta.pk)


@login_required
@role_required(*ROLES_VENTAS)
def sale_pdf(request, pk):
    """Descarga la factura A4 o la abre en el visor PDF para imprimir."""
    from company.pdf_a4 import respuesta_pdf

    venta = _venta(request, pk)
    cfg = obtener_configuracion_empresa(venta.empresa)
    ref = documentos.referencia_venta(venta, cfg['facturacion'])
    return respuesta_pdf(documentos.pdf_factura(venta), f'Factura_{ref}', descargar=request.GET.get('vista') != '1')


def _enviar_correo(envio, *, requiere_entrega=False):
    """Envía el PDF al destinatario del `EnvioVenta` y actualiza su estado.
    Nunca lanza: un fallo SMTP queda registrado y la venta no se ve afectada."""
    venta = envio.venta
    cfg = obtener_configuracion_empresa(venta.empresa)
    emp, correo_cfg = cfg['empresa'], cfg['correo_cfg']
    ref = documentos.referencia_venta(venta, cfg['facturacion'])
    nombre_emp = emp.nombre_comercial or emp.razon_social or 'Su proveedor'
    cuerpo = (f'Hola {venta.cliente.nombre_completo},\n\n'
              f'Adjuntamos su factura {ref} por {emp.simbolo_moneda or "$"}{documentos._num(venta.total)}.\n'
              f'Gracias por su compra.\n\n{correo_cfg.firma or nombre_emp}')
    try:
        usar_gmail = gmail_seleccionado()
        conexion = None if usar_gmail else get_connection(timeout=15)
        if requiere_entrega and conexion is not None and conexion.__class__.__module__ in {
            'django.core.mail.backends.console', 'django.core.mail.backends.dummy',
            'django.core.mail.backends.filebased',
        }:
            raise RuntimeError('Configura un servicio de correo real en el servidor.')
        msg = EmailMessage(
            connection=conexion,
            subject=f'Factura {ref} - {nombre_emp}', body=cuerpo, to=[envio.destinatario],
            from_email=(os.getenv('COTIZACIONES_FROM_EMAIL', '').strip() or None) if usar_gmail else
                       (f'{correo_cfg.nombre_remitente or nombre_emp} <{correo_cfg.correo_remitente}>'
                        if correo_cfg.correo_remitente else None),
            reply_to=[emp.correo] if emp.correo else None)
        msg.attach(f'Factura_{ref}.pdf', documentos.pdf_factura(venta), 'application/pdf')
        enviado = enviar_gmail(msg) if usar_gmail else msg.send(fail_silently=False) == 1
        if not enviado:
            raise RuntimeError('El servicio de correo no aceptó la factura.')
    except Exception as exc:     # SMTP caído, credenciales, dirección rechazada…
        logger.warning('Falló el envío de la factura %s (%s)', ref, type(exc).__name__)
        if isinstance(exc, SMTPServerDisconnected):
            detalle = 'El servidor de correo cerró la conexión SMTP.'
        elif isinstance(exc, ErrorGmail):
            detalle = str(exc)
        else:
            detalle = 'No se pudo completar el envío de la factura. Revisa el servicio de correo.'
        envio.estado, envio.error = EnvioVenta.Estado.FALLIDO, detalle[:500]
    else:
        envio.estado, envio.error = EnvioVenta.Estado.ENVIADO, ''
    envio.save()
    return envio


def _enviar_whatsapp(envio):
    """Envía el PDF usando el remitente verificado de la empresa."""
    try:
        venta = envio.venta
        cfg = obtener_configuracion_empresa(venta.empresa)
        principal = documentos.normalizar_telefono(cfg['whatsapp_cfg'].numero_principal)
        ref = documentos.referencia_venta(venta, cfg['facturacion'])
        whatsapp.enviar_factura(
            envio.destinatario, principal, documentos.pdf_factura(venta), f'Factura_{ref}.pdf',
        )
    except Exception as exc:
        logger.warning('Falló el envío WhatsApp de la venta %s: %s', envio.venta_id, type(exc).__name__)
        detalle = str(exc) if isinstance(exc, whatsapp.ErrorWhatsApp) else 'No se pudo preparar la factura para WhatsApp.'
        envio.estado, envio.error = EnvioVenta.Estado.FALLIDO, detalle[:500]
    else:
        envio.estado, envio.error = EnvioVenta.Estado.ENVIADO, ''
    envio.save()
    return envio


def _notificar_envio_factura(request, venta, destino, *, automatico=False):
    try:
        validate_email(destino)
    except ValidationError:
        if automatico:
            messages.warning(request, 'Venta guardada. El cliente no tiene un correo registrado válido.')
        else:
            messages.error(request, 'Indica un correo válido para enviar la factura.')
        return
    envio = _enviar_correo(EnvioVenta(
        empresa=venta.empresa, venta=venta, canal=EnvioVenta.Canal.CORREO, destinatario=destino,
        estado=EnvioVenta.Estado.FALLIDO, usuario=request.user,
    ), requiere_entrega=True)
    if envio.estado == EnvioVenta.Estado.ENVIADO:
        messages.success(request, f'Factura enviada a {destino}.')
    else:
        messages.warning(request, f'Factura {venta.numero} guardada. {envio.error} Puedes reintentar el envío.')


def enviar_factura_pos_al_cliente(request, venta):
    """Usa el correo registrado de la venta después de confirmar la transacción."""
    try:
        _notificar_envio_factura(request, venta, (venta.cliente.email or '').strip(), automatico=True)
    except Exception:
        logger.exception('No se pudo procesar el envío automático de la venta %s', venta.pk)
        messages.warning(request, 'Venta guardada. No se pudo procesar el correo de la factura.')


def _resultado_envio(request, venta):
    if request.headers.get('Accept') == 'application/json':
        avisos = [{'texto': str(aviso), 'tipo': aviso.level_tag} for aviso in messages.get_messages(request)]
        return JsonResponse({'avisos': avisos})
    return _volver(venta)


@login_required
@role_required(*ROLES_VENTAS)
@require_POST
def sale_email(request, pk):
    """Envía la factura PDF por correo (al del cliente o a uno indicado)."""
    venta = _venta(request, pk)
    destino = (request.POST.get('correo') or venta.cliente.email or '').strip()
    _notificar_envio_factura(request, venta, destino)
    return _resultado_envio(request, venta)


@login_required
@role_required(*ROLES_VENTAS)
@require_POST
def sale_whatsapp(request, pk):
    """Envía la factura por ambos canales al contacto registrado."""
    venta = _venta(request, pk)
    cliente = venta.cliente
    telefono = documentos.normalizar_telefono(cliente.celular) or documentos.normalizar_telefono(cliente.telefono)
    correo = (cliente.email or '').strip()

    if telefono:
        envio = _enviar_whatsapp(EnvioVenta(
            empresa=venta.empresa, venta=venta, canal=EnvioVenta.Canal.WHATSAPP,
            destinatario=telefono, estado=EnvioVenta.Estado.FALLIDO, usuario=request.user,
        ))
        if envio.estado == EnvioVenta.Estado.ENVIADO:
            messages.success(request, 'Meta aceptó la factura para envío por WhatsApp.')
        else:
            messages.error(request, f'WhatsApp: {envio.error} Puedes reintentar desde el historial de envíos.')
    else:
        messages.warning(request, 'El cliente no tiene un número de WhatsApp válido registrado.')

    if request.POST.get('canal') == 'whatsapp':
        return _resultado_envio(request, venta)

    try:
        validate_email(correo)
    except ValidationError:
        messages.warning(request, 'El cliente no tiene un correo electrónico válido registrado.')
    else:
        envio = _enviar_correo(EnvioVenta(
            empresa=venta.empresa, venta=venta, canal=EnvioVenta.Canal.CORREO,
            destinatario=correo, estado=EnvioVenta.Estado.FALLIDO, usuario=request.user,
        ), requiere_entrega=True)
        if envio.estado == EnvioVenta.Estado.ENVIADO:
            messages.success(request, 'La factura se envió por correo electrónico.')
        else:
            messages.error(request, 'Falló el envío por correo. Revisa el historial de envíos.')
    return _volver(venta)


@login_required
@role_required(*ROLES_VENTAS)
@require_POST
def envio_reintentar(request, pk, envio_pk):
    """Reintenta un envío por correo que falló (suma un intento al mismo registro)."""
    venta = _venta(request, pk)
    envio = get_object_or_404(EnvioVenta, pk=envio_pk, venta=venta, empresa=venta.empresa)
    if envio.estado != EnvioVenta.Estado.FALLIDO:
        messages.info(request, 'Solo se pueden reintentar envíos que hayan fallado.')
        return _volver(venta)
    envio.intentos += 1
    envio.usuario = request.user
    if envio.canal == EnvioVenta.Canal.WHATSAPP:
        _enviar_whatsapp(envio)
    else:
        _enviar_correo(envio, requiere_entrega=True)
    if envio.estado == EnvioVenta.Estado.ENVIADO:
        messages.success(request, f'Enviado a {envio.destinatario}.')
    else:
        messages.error(request, 'El reintento falló. Revisa la configuración o los datos del destinatario.')
    return _volver(venta)


@login_required
@role_required(*ROLES_VENTAS)
def sale_historial(request, pk):
    """Historial de modificaciones de la venta (anulaciones, cambios de pago,
    notas, devoluciones…) con usuario, fecha, motivo y valores anterior/nuevo."""
    from django.shortcuts import render
    venta = _venta(request, pk)
    return render(request, 'sales/sale_historial.html', {
        'venta': venta, 'registros': venta.historial.select_related('usuario'), 'seccion_activa': 'ventas'})


@login_required
@role_required(*ROLES_VENTAS)
def sale_cambiar_pago(request, pk):
    """Cambio de forma de pago de una venta (efectivo, transferencia, tarjeta o
    mixto) con motivo y confirmación. Ver `sales.pagos` para las reglas."""
    from decimal import Decimal, InvalidOperation

    from django.shortcuts import render

    from company.models import PaymentMethod
    from . import pagos

    venta = _venta(request, pk)
    metodos = [m for m in PaymentMethod.activos_de(venta.empresa) if m.codigo != pagos.CODIGO_CREDITO]
    por_id = {str(m.pk): m for m in metodos}
    contexto = {'venta': venta, 'metodos': metodos, 'pagos_actuales': venta.pagos.select_related('metodo_pago'),
                'filas': range(pagos.MAXIMO_PAGOS), 'seccion_activa': 'ventas', 'motivo': '', 'enviado': []}
    if request.method == 'POST':
        ids, valores = request.POST.getlist('pago_metodo'), request.POST.getlist('pago_valor')
        motivo = request.POST.get('motivo', '')
        contexto.update(motivo=motivo, enviado=list(zip(ids, valores)))
        try:
            if request.POST.get('confirmar') != 'on':
                raise ValueError('Confirma la operación para continuar.')
            lineas = []
            for metodo_id, valor in zip(ids, valores):
                if not metodo_id and not valor.strip():
                    continue                                   # fila vacía
                metodo = por_id.get(metodo_id)
                if metodo is None:
                    raise ValueError('Método de pago inválido o inactivo.')
                try:
                    lineas.append((metodo, Decimal(valor.replace(',', '.'))))
                except (InvalidOperation, AttributeError):
                    raise ValueError('Indica un valor numérico en cada método de pago.')
            pagos.cambiar_forma_pago(venta, request.user, lineas, motivo)
        except ValueError as exc:
            messages.error(request, str(exc))
        else:
            messages.success(request, f'Forma de pago de {venta.numero} actualizada. El cambio quedó en el historial de la venta.')
            return _volver(venta)
    return render(request, 'sales/sale_cambiar_pago.html', contexto)

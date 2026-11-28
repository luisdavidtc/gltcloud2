from django.db import IntegrityError, transaction
from django.utils import timezone

from sales.models import Sale

from .models import Cobro, ConfiguracionRecaudo, EventoCobro


class ErrorRecaudo(ValueError):
    pass


def _verificar_entorno(configuracion, adaptador):
    if (adaptador.entorno != 'sandbox' or not configuracion.habilitado_sandbox
            or configuracion.proveedor != adaptador.codigo or not configuracion.comercio):
        raise ErrorRecaudo('La integración Sandbox no está habilitada para este comercio.')


@transaction.atomic
def preparar_cobro(*, empresa, venta_id, vence_en):
    venta = Sale.objects.select_for_update().get(pk=venta_id, empresa=empresa)
    configuracion = ConfiguracionRecaudo.objects.get(empresa=empresa)
    if not configuracion.habilitado_sandbox or not configuracion.comercio or not configuracion.proveedor:
        raise ErrorRecaudo('Configura primero el recaudo Sandbox de la empresa.')
    if venta.estado != Sale.Estado.PENDIENTE or venta.total <= 0 or vence_en <= timezone.now():
        raise ErrorRecaudo('El cobro requiere una venta pendiente con saldo y vigencia válidos.')
    cobro = venta.cobros_glt.filter(estado__in=[
        Cobro.Estado.NUEVO, Cobro.Estado.PENDIENTE, Cobro.Estado.RECAUDADO, Cobro.Estado.REVISION,
    ]).first()
    if cobro:
        if cobro.monto != venta.total:
            raise ErrorRecaudo('El importe de la venta cambió desde la creación del cobro.')
        return cobro
    return Cobro.objects.create(
        venta=venta, configuracion=configuracion, proveedor=configuracion.proveedor,
        comercio=configuracion.comercio, monto=venta.total, vence_en=vence_en,
    )


def generar_qr(*, empresa, referencia, adaptador):
    cobro = Cobro.objects.select_related('configuracion').get(referencia=referencia, venta__empresa=empresa)
    _verificar_entorno(cobro.configuracion, adaptador)
    if cobro.proveedor != adaptador.codigo or cobro.comercio != cobro.configuracion.comercio:
        raise ErrorRecaudo('La vinculación del comercio cambió.')
    if cobro.vence_en <= timezone.now() or cobro.estado not in (Cobro.Estado.NUEVO, Cobro.Estado.PENDIENTE):
        raise ErrorRecaudo('El cobro ya no admite la generación de un QR.')
    if cobro.estado == Cobro.Estado.PENDIENTE:
        return cobro
    qr = adaptador.crear_qr(comercio=cobro.comercio, referencia=cobro.referencia,
                           monto=cobro.monto, moneda=cobro.moneda, vence_en=cobro.vence_en)
    if (not qr.referencia_proveedor or len(qr.referencia_proveedor) > 180 or not qr.contenido
            or qr.vence_en <= timezone.now()):
        raise ErrorRecaudo('El adaptador devolvió un QR inválido.')
    Cobro.objects.filter(pk=cobro.pk, estado=Cobro.Estado.NUEVO, vence_en__gt=timezone.now()).update(
        referencia_proveedor=qr.referencia_proveedor, contenido_qr=qr.contenido,
        vence_en=min(cobro.vence_en, qr.vence_en), estado=Cobro.Estado.PENDIENTE,
    )
    cobro.refresh_from_db()
    if cobro.estado != Cobro.Estado.PENDIENTE:
        raise ErrorRecaudo('El cobro cambió de estado durante la generación.')
    return cobro


def recibir_confirmacion(*, empresa, adaptador, cuerpo, cabeceras):
    configuracion = ConfiguracionRecaudo.objects.get(empresa=empresa)
    _verificar_entorno(configuracion, adaptador)
    evento = adaptador.verificar_confirmacion(comercio=configuracion.comercio, cuerpo=cuerpo, cabeceras=cabeceras)
    with transaction.atomic():
        cobro = Cobro.objects.select_for_update().get(
            referencia=evento.referencia, venta__empresa=empresa,
            proveedor=adaptador.codigo, comercio=configuracion.comercio,
        )
        if (evento.comercio != cobro.comercio or not cobro.referencia_proveedor
                or evento.referencia_proveedor != cobro.referencia_proveedor):
            raise ErrorRecaudo('El comercio o la referencia de la confirmación no coincide.')
        if (not evento.evento or not evento.transaccion or len(evento.evento) > 180
                or len(evento.transaccion) > 180 or len(evento.moneda) != 3 or not evento.monto.is_finite()
                or not 0 < evento.monto < 10**12 or evento.monto.as_tuple().exponent < -2):
            raise ErrorRecaudo('La confirmación contiene datos inválidos.')
        anterior = cobro.eventos.filter(id_externo=evento.evento).first()
        if anterior:
            if (anterior.transaccion, anterior.monto, anterior.moneda) != (evento.transaccion, evento.monto, evento.moneda):
                raise ErrorRecaudo('El identificador del evento se reutilizó con datos distintos.')
            return anterior
        if cobro.estado == Cobro.Estado.RECAUDADO:
            resultado = ('duplicado' if (evento.transaccion, evento.monto, evento.moneda) ==
                         (cobro.transaccion_proveedor, cobro.monto, cobro.moneda) else 'recaudo_adicional')
        elif (evento.monto != cobro.monto or evento.moneda != cobro.moneda
              or cobro.estado != Cobro.Estado.PENDIENTE or cobro.vence_en <= timezone.now()):
            if cobro.estado == Cobro.Estado.PENDIENTE:
                cobro.estado = Cobro.Estado.REVISION
                cobro.save(update_fields=['estado'])
            resultado = 'revision'
        else:
            try:
                with transaction.atomic():
                    Cobro.objects.filter(pk=cobro.pk).update(
                        estado=Cobro.Estado.RECAUDADO, confirmado_en=timezone.now(),
                        transaccion_proveedor=evento.transaccion,
                    )
            except IntegrityError:
                cobro.estado = Cobro.Estado.REVISION
                cobro.save(update_fields=['estado'])
                resultado = 'transaccion_repetida'
            else:
                resultado = 'recaudado'
        return cobro.eventos.create(id_externo=evento.evento, transaccion=evento.transaccion,
                                    monto=evento.monto, moneda=evento.moneda, resultado=resultado)


def vencer_cobros(*, empresa):
    return Cobro.objects.filter(
        venta__empresa=empresa, estado__in=[Cobro.Estado.NUEVO, Cobro.Estado.PENDIENTE],
        vence_en__lte=timezone.now(),
    ).update(estado=Cobro.Estado.VENCIDO)


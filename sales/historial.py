"""Escritura del historial auditable de ventas (`HistorialVenta`, solo inserción)."""

from .models import HistorialVenta


def registrar(venta, accion, usuario, motivo='', anterior=None, nuevo=None, referencia=''):
    """Deja constancia de una operación sobre la venta. Debe llamarse DENTRO de
    la misma transacción que hace el cambio, para que ambos queden o ninguno."""
    return HistorialVenta.objects.create(
        empresa=venta.empresa, venta=venta, accion=accion, usuario=usuario, motivo=(motivo or '').strip(),
        anterior=anterior or {}, nuevo=nuevo or {}, referencia=referencia)


def estado_actual(venta):
    """Foto de los valores sensibles de la venta, para comparar antes/después."""
    credito = getattr(venta, 'credito', None)
    return {
        'estado': venta.estado, 'total': venta.total, 'metodo_pago': venta.metodo_pago,
        'pagos': [{'metodo': p.metodo_pago.nombre, 'valor': p.valor} for p in venta.pagos.select_related('metodo_pago')],
        'saldo_credito': credito.saldo_pendiente if credito is not None else None,
    }

"""Eventos operativos compatibles con las preferencias de la empresa."""

EVENTOS_NOTIFICABLES = (
    ('banco', 'Depósito o retiro de banco'),
    ('ingreso', 'Nuevo ingreso'),
    ('egreso', 'Nuevo egreso'),
    ('apertura_caja', 'Apertura de caja'),
    ('cierre_caja', 'Cierre de caja'),
)

EVENTOS_SERVICIO = (
    ('servicio_listo', 'Servicio listo para entrega · Dueño'),
    ('servicio_listo_cliente', 'Servicio listo para entrega · Cliente'),
)

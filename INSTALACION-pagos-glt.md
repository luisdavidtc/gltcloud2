# Pagos GLT · núcleo de integración

Este paquete instala una aplicación Django aislada, sin credenciales, rutas públicas ni conexión bancaria. El simulador pertenece únicamente a las pruebas. Su contenido QR de prueba no puede iniciar una transferencia. Este paquete no conecta todavía el botón de cobro del POS ni contabiliza ventas.

## Instalación en una copia de GLT

1. Extrae el paquete en la raíz del ERP. Conserva la carpeta pagos_glt.
2. Añade 'pagos_glt.apps.PagosGLTConfig' a INSTALLED_APPS en erp_config/settings.py.
3. Comprueba que las migraciones previas de GLT estén aplicadas, incluida sales.0026_responsables_pos. Ejecuta python manage.py migrate pagos_glt.
4. Ejecuta python manage.py test pagos_glt una vez que la cadena histórica de migraciones del ERP permita iniciar una base de pruebas. En la copia revisada, una migración antigua de company impide esa inicialización desde cero. Para verificar la lógica del paquete se usó una base desechable creada desde los modelos, sin aplicar las migraciones históricas.

La configuración está deshabilitada por defecto para cada empresa. No actives esta integración en tu base de producción. Nunca uses el simulador para confirmar un cobro real.

## Contrato del adaptador

AdaptadorRecaudo declara la generación de QR con monto Decimal, moneda COP, referencia GLT y vencimiento, y la validación y normalización de confirmaciones. La creación debe ser idempotente por referencia. Antes de devolver una confirmación, el adaptador debe autenticarla según el contrato oficial, verificar su estado definitivo y obtener los identificadores de comercio, referencia, evento y transacción. Conserva los secretos fuera de los modelos y del código.

1. preparar_cobro recibe una Sale existente en estado pendiente, valida empresa e importe, y devuelve su cobro vigente o crea una referencia nueva.
2. generar_qr solicita el QR al adaptador y registra su contenido y vencimiento. El adaptador del proveedor es responsable del formato interoperable.
3. recibir_confirmacion valida comercio, referencias, monto y moneda. Registra eventos repetidos sin volver a recaudar y envía a revisión los pagos tardíos o inconsistentes. El estado recaudado pertenece al cobro y no cambia automáticamente la venta.
4. vencer_cobros marca pendientes vencidos. Aún falta conectar la tarea periódica y comprobar con el proveedor el tratamiento de pagos tardíos y la cancelación remota.

## Puesta en marcha pendiente

- Vincular un comercio Sandbox por empresa y confirmar que el dinero se liquida en su propia cuenta.
- Implementar generación de QR, firma de webhook, consulta de estado, cancelación y conciliación con la documentación oficial del proveedor.
- Conectar el POS a la creación de la venta pendiente y diseñar la reserva de inventario y su liberación cuando vence la operación. Mostrar el QR y actualizar el estado del cobro en el POS.
- Conectar un cierre transaccional que, tras confirmar el recaudo, asigne consecutivo, registre SalePayment, aplique inventario, refleje el pago electrónico en caja y use los servicios contables. Verificar que Reportes solo incorpore las ventas confirmadas.
- Ejecutar el Sandbox oficial con pagos válidos, duplicados, vencidos, cancelados, diferencias de importe, reintentos y cruces de empresa antes de autorizar producción.

# Entrega POS — Fases 1 a 6

Aplicar: `python manage.py migrate` (inventory 0016-0017 y sales 0020-0024). Solo AÑADEN tablas/columnas/opciones; no tocan
datos. Verificado sobre una copia de `db.sqlite3`: las 20 ventas intactas y las 161 pantallas nuevas responden 200 con tus ventas reales.
Variables nuevas opcionales en `.env` (ver `.env.example`): `WHATSAPP_CLOUD_TOKEN`, `WHATSAPP_CLOUD_PHONE_ID`, `WHATSAPP_CLOUD_API_VERSION`.

## Menú Acciones del detalle de venta
Imprimir (Ticket 80 mm, Carta, PDF, Correo PDF) · Comunicación (WhatsApp) · Garantía · Notas (crédito, débito) · Gestión (Cambio forma pago, Ver cambios) y el botón Anular existente.

## 1. Acciones de factura
PDF (`/ventas/<id>/pdf/`), correo con PDF adjunto, WhatsApp. Cada envío queda en `EnvioVenta` (usuario, destino, estado, error, intentos) y los fallidos se reintentan. Un envío nunca modifica ni bloquea la venta. Permiso `ventas.documentos`.

## 2. Trazabilidad
`HistorialVenta` (solo inserción): usuario, fecha, acción, motivo, valores anteriores y nuevos. Anular exige motivo (≥5) y confirmación; guarda motivo/usuario/fecha. "Ver cambios" muestra el historial. Una venta con notas crédito/débito ya no se puede anular (evita duplicar inventario, caja y cartera).

## 3. Cambio de forma de pago (`ventas.cambiar_pago`, gerente/admin)
Efectivo, transferencia, tarjeta y mixto (hasta 3); suma exacta del total. El efectivo se ajusta en la caja con un movimiento NUEVO (los anteriores no se editan); el pago anterior y el nuevo quedan en el historial. Solo con la caja de la venta abierta (el cierre de caja acredita a tesorería por método); en cajas cerradas se usa nota crédito/débito. El reverso de caja por anulación ahora opera sobre el neto.

## 4. Notas crédito / débito (`ventas.notas`, cajero/admin) y devoluciones
- Nota crédito: líneas y cantidades (no más de lo vendido), motivo, detalle. Inventario: reingresa stock con movimiento `nota_credito` (Kardex lo muestra como devolución). Dinero: venta de contado → reembolso por el método elegido (efectivo sale de la caja abierta de quien emite; otros métodos, de tesorería); venta a crédito → primero baja el saldo de Créditos Activos y el cupo del cliente, y solo el excedente ya pagado se reembolsa.
- Nota débito: cargo adicional; en crédito suma al saldo y al cupo, en contado se cobra en el acto.
- Numeración NC-/ND- por empresa, PDF, detalle, token anti-doble-clic, documentos inmutables. La factura original nunca cambia.
- Cambio de producto = nota crédito + nueva venta en el POS (no hay un flujo combinado de una sola pantalla).

## 5. Garantías (`ventas.garantias`)
Alta por ítem (1-36 meses) con condiciones y observaciones; lista con búsqueda (producto, cliente, documento, nº de venta) y filtros vigente / por vencer / vencida / reclamada / anulada; reclamos con observación; se anulan solas si el ítem se devuelve por completo o la venta se anula. Menú "Garantías".

## 6. WhatsApp
Con `WHATSAPP_CLOUD_TOKEN` y `WHATSAPP_CLOUD_PHONE_ID` (API oficial de Meta) el envío es automático con estado y reintento; sin ellos se abre WhatsApp por enlace wa.me. Usa las plantillas de Configuración → WhatsApp (venta y garantía).

## Pruebas
Nuevas: `sales.tests_acciones` (11), `tests_trazabilidad` (4), `tests_cambio_pago` (8), `tests_notas` (15), `tests_garantias` (9), `tests_whatsapp` (6), `tests_flujo_pos` (2) más los de Kardex y crédito de la entrega anterior. Ver resultado de la suite completa en el mensaje de entrega.

## LÍMITES CONOCIDOS (lee esto)
1. **WhatsApp real no probado**: no hay credenciales; la API se probó solo con simulaciones. Meta entrega texto libre solo dentro de las 24 h posteriores a un mensaje del cliente; fuera de esa ventana exige plantillas aprobadas (no implementadas): el envío queda "fallido" con el motivo y se puede usar el enlace manual.
2. **Contabilidad**: el módulo `accounting` no recibe asientos de ventas en el código actual, por lo tanto tampoco de notas ni cambios de pago. Sí se actualizan caja, tesorería, inventario/Kardex y cartera.
3. **Autorización**: anulaciones, cambios de pago y notas se controlan con privilegios por rol + motivo + confirmación y quedan auditados; no hay clave de supervisor.
4. **Caja**: el módulo de caja solo admite admin/vendedor/cajero; por eso `ventas.notas` es por defecto de cajero/admin (un gerente puede recibir el privilegio, pero no podrá mover efectivo).
5. **Cambio de forma de pago** solo con la caja de la venta abierta; ventas a crédito se gestionan con abonos/notas.
6. No se envía WhatsApp automático al crear la venta; es una acción del menú.
7. Hallazgos previos NO tocados: `python manage.py test` sin argumentos falla por dos scripts de la raíz (`test_correo_aislado.py`, `test_pos_api_aislado.py`); reparaciones descuentan `Product.stock` (campo heredado); `.env` del ZIP trae la clave SMTP en texto plano.

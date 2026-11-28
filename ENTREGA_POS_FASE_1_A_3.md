# Entrega POS — Fases 1 a 3 (acciones de factura, trazabilidad, cambio de forma de pago)

Aplicar: `python manage.py migrate` (sales 0021 y 0022; solo AÑADEN tablas/columnas, no tocan datos).

## Fase 1 — Acciones de factura (menú "Acciones" del detalle de venta)
- **Ticket 80 mm y Carta:** ya existían (`sale_print`); ahora están en el menú Acciones.
- **PDF descargable** (`/ventas/<id>/pdf/`): factura carta con datos de la empresa, cliente, ítems, base/IVA/total, pagos y,
  si aplica, saldo del crédito. Marca "ANULADA" en el título.
- **Correo PDF:** envía el PDF adjunto (usa el SMTP del `.env` y el remitente/firma de Configuración → Correo).
  Cada envío queda en `EnvioVenta` (usuario, destinatario, estado, error, intentos). Si falla, la venta no se afecta y aparece
  **Reintentar** en "Envíos del comprobante".
- **WhatsApp por enlace (wa.me):** abre WhatsApp con el mensaje de Configuración → WhatsApp (`mensaje_venta`), con el número
  normalizado (celular colombiano → 57…). No requiere proveedor ni bloquea la venta; queda registrado como "Compartido".
- Permiso nuevo `ventas.documentos` (vendedor por defecto).

## Fase 2 — Trazabilidad y anulación
- `HistorialVenta` (solo inserción; no se puede editar ni borrar): usuario, fecha, acción, motivo, valores anteriores y nuevos.
- **Anular venta** ahora exige **motivo (≥ 5 caracteres) y casilla de confirmación**; guarda motivo, usuario y fecha en la venta
  y en el historial, dentro de la misma transacción (stock, caja y crédito siguen igual que antes). Doble clic no repite nada.
- Pantalla **Ver cambios** (`/ventas/<id>/historial/`).
- Los tests existentes que anulaban sin motivo se actualizaron para enviarlo (cambio de contrato intencional).

## Fase 3 — Cambio de forma de pago
- Menú Acciones → **Cambio forma pago** (permiso `ventas.cambiar_pago`, por defecto gerente y admin).
- Admite efectivo, transferencia, tarjeta, Nequi, etc. y **pagos mixtos** (hasta 3); los valores deben sumar exactamente el total.
- **Caja:** solo el efectivo mueve la caja; la diferencia se registra como un movimiento NUEVO (ingreso o ajuste negativo)
  ligado a la venta. Los movimientos anteriores no se editan. Al anular después, el reverso de caja se calcula sobre el **neto**
  (se ajustó `cashregister.services.reversar_venta_en_caja` para eso; mismo comportamiento para ventas sin cambios).
- Solo mientras la **caja de la venta siga abierta** (el cierre de caja acredita a tesorería lo vendido por método; una caja cerrada
  no se reescribe). Ventas de cajas cerradas o a crédito: nota crédito/débito o abonos en Créditos.
- El pago anterior y el nuevo quedan en el historial de la venta con motivo y usuario.

## Pruebas
`sales.tests_acciones` (11), `sales.tests_trazabilidad` (4), `sales.tests_cambio_pago` (8) + regresión Suite completa por aplicaciones: 559 tests OK (3 omitidos que ya venían así).

## PENDIENTE (fases 4 a 6) — no implementado todavía
4. Notas crédito/débito, devoluciones y cambios de producto (inventario, caja/tesorería, cartera y Kardex).
5. Garantías (registro y consulta).
6. WhatsApp con proveedor oficial (envío automático, estado y reintento). Hoy solo enlace manual.
Además: la contabilidad (módulo `accounting`) no recibe asientos de ventas en el código actual; integrarla es un trabajo aparte.
La **autorización** de anulaciones se resuelve con privilegios por rol + motivo + confirmación; una clave de supervisor no está implementada.

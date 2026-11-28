# Crédito y Plan separe en el POS + módulo Créditos

## Qué hace
Al pulsar **Confirmar Venta**, el campo *Forma de pago* es ahora un desplegable: **Contado / Crédito / Plan separe**.
- **Contado**: exactamente igual que antes (sin cambios).
- **Crédito / Plan separe**: los métodos de pago pasan a ser *abono inicial opcional*. El saldo queda como cuenta por cobrar y aparece en **Créditos → Créditos activos** con los datos del cliente. Allí se puede **agregar pagos** (abonos) hasta saldar; al llegar a $0 pasa a *Pagado*.

## Archivos
Nuevos: `creditos/` (app: models, services, views, urls, migración 0001) y `templates/creditos/credito_list.html`, `credito_detail.html`.
Modificados (cambios mínimos): `erp_config/settings.py` (+app), `erp_config/urls.py` (+ruta `/creditos/`), `templates/base.html` (solo el enlace "Créditos activos"), `templates/sales/sale_form.html` (desplegable + avisos), `static/js/sale_form.js`, `sales/views.py` (rama en `sale_create` y guardia en `sale_void`).
No hay migraciones en `sales` ni en ninguna app existente (solo `creditos/0001`, aditiva).

## Decisiones (revisables)
- El saldo financiado se guarda como un `SalePayment` con un método interno "Crédito"/"Plan separe" (se crea **inactivo** si no existe, no sale como botón). Así `suma de pagos = total` y los reportes siguen cuadrando.
- Crédito/Plan separe **exigen un cliente real** (no Cliente Mostrador).
- Crédito suma al `saldo_utilizado` del cliente y lo baja con cada abono; el cupo solo se valida si el cliente tiene límite > 0. Plan separe no usa cupo.
- Abonos en efectivo suman a la caja abierta del usuario (exige caja abierta). Abonos por otros métodos no mueven caja.
- No se puede anular una venta a crédito que ya tenga abonos posteriores.
- Fecha de vencimiento opcional.

## Importante al desplegar
1. `python manage.py migrate` (crea las tablas de `creditos`).
2. El módulo **`creditos` debe estar activo para la empresa** (Superadmin → módulos). En la BD enviada está **desactivado para CONECT ACCESORIOS** (solo activo en AFAR SAS); sin eso no verás el desplegable ni el menú.
3. En producción, `collectstatic` para actualizar `sale_form.js`.

## Pruebas
`manage.py check` OK; 60 pruebas existentes de sales/cashregister/clients OK; prueba de flujo completo (crédito, plan separe, abonos, exceso, caja, anulación, contado) OK en copia de la BD.

## Fuera de alcance
Cuotas, mora automática y entrega del producto en plan separe (los otros ítems del menú siguen "Próximamente").

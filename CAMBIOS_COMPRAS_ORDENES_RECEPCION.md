# Órdenes de compra + Recepción de mercancía

## Flujo
Orden (borrador → pendiente → aprobada) → Recepción total o parcial (parcialmente recibida / recibida)
→ Factura de compra (contado o crédito) → Caja / Tesorería / Cuenta por pagar.

**El inventario y el Kardex solo cambian en `confirmar_recepcion`.** Crear, editar, enviar o aprobar una orden,
y guardar una recepción en borrador, no tocan stock.

## Archivos nuevos
- `purchases/ordenes.py` (servicios), `purchases/views_ordenes.py`, `purchases/tests_ordenes.py`
- `purchases/migrations/0005_ordenes_recepciones.py` (solo crea tablas; no altera datos)
- `templates/purchases/`: `orden_list|form|detail`, `recepcion_list|form|detail|facturar`, `documento_print`, `_estado_badge`

## Archivos modificados (cambios mínimos)
- `purchases/models.py`: modelos nuevos al final (`OrdenCompra`, `ItemOrdenCompra`, `RecepcionMercancia`, `ItemRecepcion`, `EventoCompra`, `ConsecutivoCompras`).
- `purchases/services.py`: `confirmar_compra` NO suma stock si la compra es la factura de una recepción (3 líneas).
- `purchases/forms.py`, `urls.py`, `admin.py`: formularios, rutas y admin nuevos (aditivo).
- `security/privilegios.py`: 7 privilegios nuevos en el módulo Compras.
- `templates/base.html`: los dos enlaces "Próximamente" del submenú Compras ahora apuntan a los módulos reales.

## Reglas
- Consecutivos por empresa: `OC-000001`, `RM-000001` (UPDATE atómico, sin MAX+1).
- Solo entra al inventario lo aceptado = recibido − dañado − devuelto, sin superar lo pendiente de la orden.
- Doble clic / doble pestaña: la recepción se bloquea, se revalida el estado y cada movimiento de Kardex tiene `clave` única (`recepcion:<id>:<item>`).
- Una recepción se factura una sola vez (`RecepcionMercancia.compra` OneToOne).
- Totales: misma fórmula que `Compra.recalcular()` (descuento % de cabecera, IVA sobre la base).

## Permisos (Configuración → Roles y privilegios)
`compras.ordenes_ver|crear|aprobar`, `compras.recepciones_ver|crear|confirmar`, `compras.facturar`.
Defaults: vendedor ve/crea órdenes; compras gestiona todo; inventario ve/registra/confirma recepciones; admin todo.
Multiempresa/sucursal: todo se filtra por `request.empresa` (cada sucursal es una Empresa en este ERP).

## Pasos para aplicar
1. Respaldar BD. 2. Copiar los archivos. 3. `python manage.py makemigrations --check --dry-run` (debe decir "No changes detected").
4. `python manage.py migrate` 5. `python manage.py test purchases security` 6. Reiniciar servidor.

## Límites conocidos
- Este entorno no tenía Django: la migración está escrita a mano y el código NO se ejecutó aquí (solo compilación y revisión estática). Corre los pasos 3 y 5.
- Contabilidad no tiene aún modelos (asientos): no se generan asientos; los datos quedan listos (IVA, descuentos, totales por factura de compra).
- "Créditos activos" es de cartera de clientes; las compras a crédito usan la `CuentaPorPagar` existente (sin abonos todavía).
- Una recepción confirmada no se anula desde la interfaz (revertir stock exige una devolución a proveedor, no existente).

# Entrega: Kardex de inventario + corrección de venta a crédito en POS

## Antes de usar: aplicar migraciones
    python manage.py migrate
Aplica `inventory.0016` (columna opcional nueva) y `sales.0020` (restricción de factura por empresa).
Ninguna borra ni modifica registros existentes (se probó sobre una copia de `db.sqlite3`:
mismas 20 ventas y mismos números de factura antes y después). Haz copia de tu BD de todos modos.

---

## 1. BUG: venta a crédito (causa raíz)

**Síntoma:** al vender a crédito en el POS aparecía un error 500; no quedaba venta, factura ni crédito.

**Causa raíz:** `Sale.invoice_number` era `unique=True` **global**, pero el consecutivo de factura es
**por empresa** (`InvoiceSettings` por `Company`, cada una empieza en 1). La primera venta de una segunda
empresa (p. ej. AFAR SAS) pedía el nº 1, que ya tenía una venta de otra empresa →
`IntegrityError: UNIQUE constraint failed: sales_sale.invoice_number`. `sale_create` solo captura
`ValueError`, por eso llegaba como 500 y se revertía toda la transacción.
Afectaba a **cualquier** venta de esa empresa (contado o crédito); se notaba al vender a crédito.

**Corrección (mínima):** la unicidad pasa a ser por (`empresa`, `invoice_number`).
- `sales/models.py`: se quita `unique=True` y se agrega `UniqueConstraint(empresa, invoice_number)`.
- `sales/migrations/0020_invoice_number_unico_por_empresa.py`.
No se tocó la lógica de ventas, créditos, caja, clientes ni inventario.

**Verificado (flujo completo, empresa 1 y empresa 2):** la venta se registra, genera factura (consecutivo
propio por empresa), aparece en Créditos activos con saldo pendiente, descuenta stock (1 movimiento, sin
duplicados), el abono inicial entra a la caja de **su** empresa, el cliente queda con el saldo utilizado,
detalle/impresión de factura y abonos posteriores funcionan.
Tests: `creditos/tests_factura_empresas.py` (3 tests nuevos).

> Nota: en la empresa 1 el flujo de crédito ya funcionaba; el fallo reproducido es el de la segunda empresa.
> Si el error que viste ocurrió en otra empresa/situación, envía el mensaje exacto.

---

## 2. Kardex de inventario (Inventario → Kardex)

El Kardex **se deriva del historial inmutable `MovimientoInventario`** (ya alimentado por compras, ventas,
anulaciones, traslados, ajustes, conteos y tienda). No guarda datos propios, por eso:
no altera históricos, no puede duplicar movimientos (clave única ya existente) y siempre se puede
contrastar contra el inventario real.

**Pantalla:** fecha, documento, tipo (compra, venta, devolución, ajuste, traslado, baja, saldo inicial),
entradas, salidas, costo unitario, costo promedio, saldo en unidades y saldo valorizado; apertura, totales
y cierre del período. Saldos corren sobre todo el historial (la apertura de un período es la real).
Aviso visible si el stock cambió sin movimiento registrado.
**Sin producto elegido:** existencias valorizadas de toda la empresa con estado de conciliación.
**Filtros:** producto (buscador), rango de fechas, sucursal (matriz + sucursales a las que el usuario tiene
acceso), bodega y tipo. **Exportar:** Excel (.xlsx) y PDF, del Kardex del producto o del resumen.

**Costo promedio:** mismas reglas del sistema — compras, traslados recibidos y ajustes de "entrada"
recalculan el promedio ponderado; devoluciones, reintegros, conteos y todas las salidas se valoran al
promedio vigente. Saldo valorizado = unidades × costo promedio posterior.
Histórico exacto: cada movimiento **nuevo** guarda `costo_promedio_posterior` (columna opcional nueva).
Los antiguos se reconstruyen con las mismas reglas (marcados con `*` si el costo de apertura es estimado).

**Cuadre con el inventario real:** cada Kardex compara su cierre con `ProductoEmpresa` (unidades y valor) y
con `ExistenciaBodega`. Si hay existencias sin historial (tu BD real tiene 6 productos así: solo existe 1
movimiento) o un descuadre, un usuario admin/inventario puede **Conciliar**: se inserta un movimiento
"Saldo inicial / conciliación" (nunca modifica ni borra movimientos existentes y no cambia el stock).
También por consola (simulación por defecto):
    python manage.py kardex_conciliar --empresa 1            # solo muestra
    python manage.py kardex_conciliar --empresa 1 --aplicar

**Permisos nuevos** (Seguridad → privilegios): `inventario.kardex_ver` (inventario, gerente, contador; admin siempre)
e `inventario.kardex_conciliar` (inventario; admin). El ítem "Kardex" del menú ya no dice "Próximamente".

**Archivos:** `inventory/kardex.py`, `inventory/views_kardex.py`, `templates/inventory/kardex.html`,
`inventory/management/commands/kardex_conciliar.py`, `inventory/tests_kardex.py` (28 tests);
cambios aditivos en `inventory/models.py` (campo + origen `saldo_inicial`), `inventory/services.py`
(parámetro opcional `costo_promedio`), `inventory/bodegas.py`, `inventory/urls.py`,
`security/privilegios.py`, `templates/base.html`; migración `inventory/0016`.

---

## 3. Pruebas
- `inventory.tests_kardex` (28) y `creditos.tests_factura_empresas` (3): OK.
- Suite por aplicaciones: **536 tests OK** (3 omitidos que ya venían omitidos).
- Cómo correrla: `python manage.py test cotizaciones core accounts dashboard clients inventory sales repairs company providers cashregister creditos purchases reports tenants platform_admin security accounting tienda municipal portal_ciudadano`

## 4. Hallazgos que NO se tocaron (funcionalidad ajena)
1. `python manage.py test` sin argumentos falla: `test_correo_aislado.py` y `test_pos_api_aislado.py` (raíz)
   reemplazan el módulo `django` al importarse. Muévelos fuera de la raíz o renómbralos (no empiezan con `test_` si los quieres fuera de la descubierta).
2. `repairs/views.py` descuenta repuestos de `Product.stock` (campo heredado), no de `ProductoEmpresa`: no
   mueve el inventario real ni deja movimiento en el Kardex.
3. El método de pago antiguo "Crédito" (sin el interruptor de venta a crédito) solo suma cupo del cliente: no crea
   el crédito en "Créditos activos". Se mantuvo tal cual.
4. `.env` incluido en el ZIP contiene la clave SMTP en texto plano: rótala y exclúyela de lo que compartas.

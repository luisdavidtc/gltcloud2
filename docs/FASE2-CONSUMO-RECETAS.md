# Fase 2 · Consumo de recetas en GLT Cloud

## Diagnóstico

El POS ya consumía insumos de platos no inventariables y reintegraba al anular. Faltaban el modo explícito por producto, las subrecetas, la política de faltantes, el tipo de Kardex y el reintegro autorizado por nota crédito. La operación conserva Caja, los documentos de venta y las existencias por empresa y bodega.

## Archivos completos

- `gastronomia/consumo_venta.py`
- `gastronomia/migrations/0006_configuracion_consumo_receta.py`
- `gastronomia/models.py`
- `gastronomia/test_consumo_concurrencia.py`
- `gastronomia/test_consumo_venta.py`
- `gastronomia/urls.py`
- `gastronomia/views_consumo.py`
- `inventory/bodegas.py`
- `inventory/kardex.py`
- `inventory/migrations/0026_configuracion_consumo_receta.py`
- `inventory/models.py`
- `inventory/services.py`
- `inventory/views.py`
- `sales/notas.py`
- `sales/views.py`
- `sales/views_notas.py`
- `static/css/gastronomia-consumo.css`
- `templates/gastronomia/consumo_producto.html`
- `templates/gastronomia/consumo_teorico.html`
- `templates/gastronomia/receta_detalle.html`
- `templates/inventory/product_form.html`
- `templates/sales/nota_credito_form.html`
- `templates/sales/sale_detail.html`
- `templates/sales/sale_form.html`
- `docs/FASE2-CONSUMO-RECETAS.md`

## Instalación

Base `b12d02494ffc746ec0a584f1cd8399b5022b0c1b`. Revisa las modificaciones posteriores antes de reemplazar archivos. Si integras también la propuesta #63, combina primero las dos ramas del grafo de migraciones de Gastronomía.

- `inventory.0026_configuracion_consumo_receta` añade los dos tipos de movimiento.
- `gastronomia.0006_configuracion_consumo_receta` añade configuración, selección por producto, trazabilidad de versión e idempotencia.

```sh
python manage.py check
python manage.py makemigrations --check --dry-run
python manage.py migrate --plan
python manage.py migrate
```

El esquema es reversible. Antes de revertir una instalación que ya registró ventas con la función, respalda los datos: retirar las tablas de la fase eliminaría metadatos de configuración y auditoría. Los movimientos existentes no se reescriben.

## Cómo probar

1. Publica una receta. Si usas una subreceta en masa o volumen, registra su rendimiento neto en la unidad de inventario; para unidades se usan sus porciones.
2. Abre Descuento de inventario y simulación desde Editar producto o el detalle de receta. Activa Por receta y guarda. La bodega y política se aplican al local. Sin bodega específica se usa la principal. El modo inicial del producto es Producto directo.
3. Simula varias porciones. Revisa los ingredientes, las cantidades requeridas y los faltantes.
4. Vende con caja abierta. En la línea de venta consulta la versión aplicada y en Kardex comprueba la salida, su documento, costo, saldo y exportación.
5. Anula la venta y verifica que se registre una entrada sin borrar la salida. En nota crédito marca el reintegro de ingredientes solo si corresponde físicamente.
6. Para faltantes, prueba Permitir con alerta, Pedir confirmación y Bloquear. Revisa las existencias negativas en el reporte de consumo. La advertencia no sustituye el control de conteos y compras.

Los reintentos del POS con el mismo token, local y usuario devuelven la venta registrada. Sin token, dos solicitudes que crean dos facturas se consideran operaciones independientes. Los consumos históricos conservan el reintegro por anulación a partir de su Kardex original. El reintegro explícito de nota crédito está disponible para ventas con la nueva captura de receta.

## Verificación y límites

- Django check, verificación de migraciones pendientes y revisión del plan.
- 14 pruebas enfocadas pasaron en SQLite, con una base de prueba preparada. Incluyen venta, merma, subreceta, reintento, alertas, confirmación, bloqueo, bodega, anulación, notas crédito, simulación y aislamiento.
- Suite ampliada: 54 aprobadas, cinco fallos reproducidos también en la base y una omitida. Los fallos base afectan permisos de Kardex/notas, historial de nota crédito y pantallas de créditos/notas.
- La prueba de concurrencia está incluida y se ejecuta solo en PostgreSQL. No hubo servidor PostgreSQL disponible. La preparación SQLite tampoco valida la cadena histórica de migraciones sobre PostgreSQL.
- Fuera de esta fase: mesas, comandas, propinas e impuesto al consumo.

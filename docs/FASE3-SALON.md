# Fase 3 · Salón y cobro por platos

## Diagnóstico

En la revisión de producción d8cd73402a9b2c329324b79e2a37c17b5d68aeab, el POS concentra numeración, productos, cobro mixto, Caja e inventario por receta. La propuesta #63 ya tenía una base aislada de mesas y comandas. El producto tiene IVA incluido en el precio y carece de un tipo de impuesto al consumo independiente para venta. Los antiguos campos de servicio/propina de Sale se retiraron. El ERP imprime tickets térmicos usando el navegador.

## Archivos completos

- `gastronomia/cobro_salon.py`
- `gastronomia/menu.py`
- `gastronomia/migrations/0007_operacion_salon.py`
- `gastronomia/models.py`
- `gastronomia/operacion_salon.py`
- `gastronomia/test_operacion_salon.py`
- `gastronomia/urls.py`
- `gastronomia/views.py`
- `static/css/operacion-salon.css`
- `static/js/operacion-salon.js`
- `templates/gastronomia/abrir_salon.html`
- `templates/gastronomia/cobrar_salon.html`
- `templates/gastronomia/comandas_salon.html`
- `templates/gastronomia/configurar_salon.html`
- `templates/gastronomia/cuenta_resumen_salon.html`
- `templates/gastronomia/cuenta_salon.html`
- `templates/gastronomia/operacion_salon.html`
- `templates/gastronomia/panel.html`
- `templates/gastronomia/precuenta_salon.html`
- `templates/gastronomia/salon_base.html`
- `templates/gastronomia/ticket_salon.html`
- `docs/FASE3-SALON.md`

## Instalación

Aplica los archivos sobre la rama indicada y ejecuta `python manage.py check`, `python manage.py makemigrations --check --dry-run`, `python manage.py migrate --plan` y `python manage.py migrate`. Se añade `gastronomia.0007_operacion_salon` sobre `0006_configuracion_consumo_receta`. Agrega tablas de configuración, zonas, mesas, cuentas, comandas y líneas, y la estación del plato. No altera ventas ni saldos históricos. Se conserva la migración de consumo de Fase 2. No combines automáticamente esta migración y las de la propuesta #63, que era un prototipo independiente.

## Prueba manual

1. En una empresa con Gastronomía activa, entra a Configurar salón, habilita el local y crea una zona y dos mesas. Las mesas se archivan desactivándolas.
2. Abre una cuenta con comensales y agrega platos con notas. Envía una ronda, añade más platos y envía otra. Cocina, Barra y Postres reciben comandas separadas. La estación se configura en la ficha del plato del menú. Los listados de estación se refrescan automáticamente.
3. Desde la comanda, imprime el ticket seleccionando papel de 80 mm en el navegador. No se ha probado con una impresora física. Una línea enviada se anula con rol autorizado y motivo y se identifica como anulada en la estación.
4. El encargado puede mover una cuenta a otra mesa libre, unir cuentas abiertas que no tengan cobros y repartir líneas aún no enviadas a una cuenta nueva.
5. Genera la precuenta informativa. Luego usa Cobrar o dividir por platos con un usuario que tenga permiso de venta y Caja abierta. Selecciona líneas enteras y una a tres formas de pago. El POS registra la venta, los pagos y el consumo de inventario. La mesa queda por limpiar al completar el saldo. Un reintento de las mismas líneas no crea una segunda venta.
6. Abre el documento registrado desde Ventas y revisa Caja y, si estaba activado para esos platos, el Kardex de consumo.

## Alcance pendiente

Esta entrega cubre el flujo anterior. Quedan fuera de este paquete el impuesto al consumo separado del IVA, la propina separada en Caja y contabilidad, los modificadores con costo e inventario, los descuentos por rol, la división por comensal o importe, la separación de líneas ya enviadas, los reportes y el bloqueo opcional de Caja. El cobro genera la venta existente; la emisión electrónica desde el cierre, el crédito de salón, los pedidos externos y las etapas de preparación también están pendientes.

La precuenta muestra el subtotal de los platos y se identifica como documento informativo. No presenta propinas ni un impuesto fiscal que todavía no esté integrado. No hay controles de cobro ficticios.

## Verificación

Pasaron 19 pruebas enfocadas en SQLite con base preparada, entre ellas activación, aislamiento, dos rondas, estaciones, anulación, traslado, unión, separación, pago mixto, cobro por platos y reintento. Django check y la verificación de cambios en migraciones se ejecutaron en el entorno local.

En PostgreSQL pasaron las pruebas de salón y consumo de receta. El ensayo de dos cobros simultáneos sobre la misma cuenta creó una sola venta y un solo movimiento de Caja. No publicar en producción sin terminar la validación fiscal, de Caja y de permisos acordada.

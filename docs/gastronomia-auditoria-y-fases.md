# Restaurantes y Gastronomía

## Auditoría del estado existente

El módulo se monta desde `erp_config/urls.py` y usa la empresa activa que resuelve
`tenants/middleware.py`. `core/modulos.py` exige Gastronomía, Inventario, Ventas y
Caja. `platform_admin` conserva el catálogo, los planes, las activaciones y la
auditoría. `security/privilegios.py` restringe configuración, fichas y costos,
lotes y acceso al panel. Las plantillas heredan la interfaz del ERP.

Inventario y Compras usan `ProductoEmpresa`, `UnidadMedida`, Bodegas,
`ExistenciaBodega` y Kardex. Gastronomía ya tiene fichas, conversiones con densidad,
lotes, propuesta FEFO, recetas versionadas y validación de ciclos. El stock queda
en Inventario. La receta conserva una captura de cantidades, mermas y costos.

El POS existente reutiliza `Sale`, `SaleItem`, `SalePayment`, Caja y los servicios
contables de ventas. El consumo de receta en venta rápida está limitado a
productos no inventariables con receta y registra movimientos. Falta distinguir
preparaciones ya efectuadas de ventas directas y vincular los consumos de comanda
con el cobro. El tablero de mesas y comandas está en la propuesta #63, fuera de
la rama principal al iniciar esta entrega.

## Entrega actual

Se conservan el alta y el historial de versiones, el control de empresa y los
permisos. `gastronomia/recetas.py` comparte la misma lógica Decimal entre guardado
y vista previa. `gastronomia/resumen_receta.py` calcula rendimiento, costos por
línea, participación en el total, costo por porción, food cost y precio sugerido.
El impuesto mostrado se toma del producto según el POS actual. El precio
sugerido es informativo y no cambia el precio, la configuración tributaria o el
inventario. Los costos de ingredientes semielaborados siguen viniendo de
Inventario. No se añade todavía costeo recursivo ni órdenes de producción.

Se actualizan `gastronomia/forms.py`, `gastronomia/views.py`, las plantillas
`receta_form.html` y `receta_ingrediente.html`, el CSS y JS del editor, y las pruebas
de recetas. La vista previa acepta únicamente los productos de la empresa
activa y usa los mismos permisos y el mismo CSRF que el formulario. Esta entrega
no necesita migraciones. Se valida en una base de prueba antes de considerar
cualquier promoción.

## Próximas fases dependientes

| Fase | Trabajo pendiente y criterio de paso |
| --- | --- |
| 1. Activación y configuración | Validar alta por plan, dependencias, alcance por sucursal y navegación por modalidad. Verificar endpoints desactivados y permisos por rol. |
| 2. Fichas, lotes y costos | Completar presentaciones, imágenes, variantes, estaciones, referencias explícitas a subrecetas, seguimiento de costos y FEFO operativo. Validar ciclos, conversión y lotes aptos. |
| 3. Producción y reservas | Extender Inventario con reservas e idempotencia compartidas. Registrar producción, mermas y consumo sin restitución de insumos transformados. Probar concurrencia real en PostgreSQL. |
| 4. Operación de salón | Integrar la propuesta #63 con reservas. Añadir traslado, unión y separación de mesas, historial KDS, estados por artículo y pruebas con impresoras reales de 58/80 mm. |
| 5. POS y Caja | Integrar cuentas parciales y separadas mediante los servicios de ventas y pagos. Separar propinas de ingresos y verificar saldo, anulaciones, impuestos y ausencia de doble descuento. |
| 6. Menú y pedidos públicos | Reusar Tienda Online y Domicilios donde sean compatibles. Implementar sesiones de mesa con vencimiento y pedidos sujetos a validación. |
| 7. Contabilidad y reportes | Conciliar producción, costo de venta, mermas y propinas con los servicios actuales. Validar balance contable, exportaciones y permisos por sucursal. |
| 8. Validación integral | Ejecutar los 18 escenarios de la especificación, regresiones del ERP y migración sobre copia PostgreSQL. Documentar activación y recuperación. |

La operación se verifica primero con una empresa de prueba. Para habilitarla,
Superadministración debe asignar el módulo y revisar las dependencias. Los
roles se configuran con los privilegios existentes. La desactivación conserva
los datos. La publicación y la activación de empresas existentes quedan fuera
de esta entrega.

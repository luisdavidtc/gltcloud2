# Restaurantes y Gastronomía

## Auditoría técnica

| Área | Implementación actual | Decisión de integración |
| --- | --- | --- |
| Empresa y sucursal | `tenants.Empresa`, `EmpresaAcceso` y `EmpresaMiddleware` resuelven y validan la sucursal activa. | Las operaciones usan `request.empresa`. Una sucursal es una empresa operativa del grupo y conserva su propio stock, caja y configuración. |
| Activación y permisos | `platform_admin.Modulo`, `EmpresaModulo`, `Plan.modulos`, `core.modulos` y `security.privilegios`. | Un código nuevo evita heredar asignaciones históricas del nombre «Restaurante» que ya aparece en el comando de catálogo. Los planes y las activaciones actuales se conservan. |
| Inventario | `Product` es el maestro, `ProductoEmpresa` contiene existencias, precios y costo por sucursal. `Bodega` y `ExistenciaBodega` separan el stock físico. `MovimientoInventario` es el registro de movimientos. | Las extensiones deben referenciar los registros existentes. Proteger las reservas tanto a nivel de producto por empresa como de bodega. |
| Salidas de inventario | `inventory.services` concentra salidas, traslados y ajustes, y hay comprobaciones y escrituras propias en ventas y otros flujos. El POS bloquea `ProductoEmpresa` al crear la venta. | Auditar todas las escrituras antes de habilitar reservas. Centralizar el cálculo de disponible y ordenar adquisición de bloqueos. La política debe cubrir los procesos tradicionales además de comandas. |
| Ventas y Caja | `Sale` asigna consecutivo mediante `InvoiceSettings`. `SaleItem`, `SalePayment` y `cashregister.services.registrar_venta_en_caja` gestionan líneas, pagos y caja. | Separar consumo de ingredientes, emisión y recaudo. La integración de factura debe reconocer las líneas ya preparadas para evitar una segunda salida. |
| Contabilidad | El ERP usa planes de cuentas y servicios de asientos en `accounting`; la habilitación y los asientos automáticos se controlan por empresa. | Definir perfiles de cuentas, causación y reversión con referencias únicas antes de integrar producción y propina. |
| Canal público y pagos | `tienda.services` y Domicilios GLT ofrecen un catálogo y despacho por empresa. `pagos_glt`, `reports`, `nomina` e `ingresos_egresos` son módulos separados. | Conservar sus límites y reutilizar sus interfaces donde encajen. El token de mesa no concede acceso a sesiones administrativas. |

## Fase 1

- Aplicación `gastronomia` con panel, configuración de modalidades y auditoría de cambios. Cada empresa o sucursal conserva su configuración al desactivar el módulo.
- Activación manual en el Superadministrador o asignación mediante el mecanismo existente de módulos de un plan. Para una activación efectiva se requieren Inventario, Ventas y Caja en la misma sucursal. La pantalla de módulos valida la selección y el acceso efectivo vuelve a comprobar dependencias.
- Privilegios `gastronomia.panel` y `gastronomia.configurar`. Los permisos se aplican en backend y navegación con el catálogo actual. El personal usa sus roles y privilegios de GLT Cloud.
- La migración `platform_admin.0009_modulo_gastronomia` agrega solo el catálogo. La migración `gastronomia.0001_initial` agrega la configuración. Ninguna asigna el módulo a empresas ni cambia sus planes.
- Integración limitada a `erp_config/settings.py`, `erp_config/urls.py`, `core/modulos.py`, `security/privilegios.py`, `templates/base.html` y la pantalla de módulos de `platform_admin`.

## Plan de fases posteriores

1. **Inventario y recetas.** Usar unidades base de GLT y conversiones dimensionales con Decimal. Los factores entre dimensiones requieren un registro específico del ingrediente. Modelar recetas con versiones y costo histórico, trazabilidad de lotes y conciliación de bodega.
2. **Producción y reservas.** Referenciar existencias por bodega. Bloquear en orden estable y conservar cantidades físicas y reservadas separadas. Incorporar vencimientos, FEFO, rendimiento y mermas. Pasar pruebas concurrentes con PostgreSQL antes de habilitar consumo y cargos.
3. **Operación de salón y cocina.** Salones, mesas, comandas y reservas de clientes vinculadas a la sucursal. Estados por producto, estaciones y consulta periódica para KDS. Imprimir desde el navegador en una vista térmica y distinguir estado solicitado de confirmación de hardware.
4. **POS y cuentas.** Extraer la operación necesaria del flujo de ventas existente para facturar cantidades preparadas y productos directos sin duplicar inventario, caja o consecutivos. Dividir montos en Decimal manteniendo total, impuestos, saldos y traza de cobros. Propina voluntaria y contabilización separada.
5. **Canal público.** Catálogo por sucursal, tokens de mesa revocables y con vencimiento, control de duplicados y autorización previa a cocina cuando se configure.
6. **Contabilidad y reportes.** Activar perfiles contables por empresa, aplicar reversos auditables y elaborar reportes y exportaciones con datos de GLT.
7. **Validación integral.** Compatibilidad del ERP, restricciones de acceso, PostgreSQL, migración desde versiones existentes y pruebas de operación y hardware.

## Activación en un entorno de prueba

Aplicar las migraciones locales, abrir **Superadministrador → Empresas → Módulos** y seleccionar **Restaurantes y Gastronomía** junto con **Inventario**, **Ventas** y **Caja** para la sucursal de prueba. Alternativamente, incluirlos en un plan y asignar ese plan a una empresa de prueba. Entrar en la sucursal y abrir **Restaurantes y Gastronomía → Configurar modalidades**.

La Fase 1 administra el alcance operativo. Sus pantallas todavía se limitan al panel de configuración.

## Fase 2 — fichas técnicas

La migración `gastronomia.0002_fichas_y_recetas` agrega una ficha opcional de clasificación por `ProductoEmpresa` y versiones de receta. El panel **Recetas e insumos** permite clasificar productos, registrar densidad, elegir ingredientes de la sucursal y consultar el costo congelado por versión. La receta usa el costo promedio de la unidad operativa, con el precio de compra como respaldo si el costo promedio está en cero. La conversión dimensional usa exclusivamente Decimal. Las cantidades y costos unitarios se guardan como cadenas decimales en la instantánea. Las recetas previas quedan consultables, y se rechazan referencias ajenas y ciclos entre versiones vigentes.

Archivos: `gastronomia/recetas.py`, modelos, formularios, vistas, rutas, migración y pruebas de la aplicación; plantillas `templates/gastronomia/receta_*` y `recetas.html`, y `static/js/gastronomia-receta.js`. La única integración adicional con otro módulo es el permiso `gastronomia.recetas`. El registro de costo teórico todavía no genera consumos ni órdenes de producción.

### Pendientes de la fase

Presentaciones comerciales, rendimientos bruto y neto, pérdidas por preparación, archivos de recetas, costos indirectos, lotes, vencimiento, FEFO y conciliación con bodegas. La definición de recetas enlazadas permite expresar subrecetas y detectar ciclos; su elaboración y consumo físico corresponden a la Fase 3. Antes de habilitar reservas hay que decidir la granularidad de existencias, auditar los puntos de salida y probar sus invariantes y concurrencia en PostgreSQL.

### Verificación

- `python manage.py check` pasó y `python manage.py makemigrations --check --dry-run` devolvió «No changes detected».
- Las 9 pruebas de Gastronomía pasaron sobre PostgreSQL 16 aislado, incluida la publicación simultánea de dos versiones de receta con números distintos.
- La suite ampliada en SQLite ejecutó 58 casos: 55 pasaron y 3 de `sales.tests_flujo_pos` fallaron al buscar `nequi` en sus datos de prueba. Los mismos tres errores se reprodujeron sin Gastronomía. No se cambió el catálogo de medios de pago ni los fixtures del POS.
- Las cantidades de 25 kg / 250 g y 50 × 18 g se comprobaron como conversiones teóricas. Las pruebas de reserva, consumo, facturación y caja gastronómica quedan pendientes junto con su implementación.

## Fase 2 — lotes y rendimiento

Las migraciones `gastronomia.0003_lotes` y `0004_rendimientos` agregan trazabilidad a `ExistenciaBodega` y amplían las versiones de receta. El permiso `gastronomia.lotes` habilita registro y consulta. Se conservan las versiones anteriores, que pueden carecer de rendimientos y porcentaje de merma.

- **Lotes.** Se registran sobre existencias ya contabilizadas, con código, fechas y cantidad en la unidad operativa. El registro y la corrección quedan auditados; no alteran stock ni valoración. Los ajustes graduales que reducen un descuadre se permiten. Para registrar una compra se usa el inventario existente antes de identificar sus lotes.
- **Consulta FEFO.** Requiere conciliación de cantidades trazadas y físicas, excluye vencimientos anteriores a la fecha local y ordena por fecha de vencimiento. Propone unidades a tomar sin reservarlas. Las alertas muestran vencidos, próximos a vencer durante siete días, diferencias y productos en el mínimo configurado.
- **Recetas.** La cantidad ingresada es neta. El porcentaje de merma calcula el bruto a costear. El rendimiento bruto y neto opcionales se anotan en la unidad del producto elaborado, se validan y quedan congelados junto con el costo.

La consulta FEFO no controla todavía las salidas de ventas, compras, ajustes, tienda o reparaciones. Hasta implementar el consumo integrado, cambios externos de stock pueden requerir conciliación manual; un descuadre bloquea la propuesta. Siguen pendientes presentaciones comerciales configurables, imágenes adjuntas de receta, costos indirectos y automatización de la relación compra–lote y FEFO en los movimientos.

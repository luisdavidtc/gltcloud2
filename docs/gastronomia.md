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

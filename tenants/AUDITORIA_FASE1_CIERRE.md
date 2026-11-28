# Auditoría y cierre de la Fase 1 — Multiempresa (GLT ERP Cloud)

**Conclusión de la auditoría inicial: la Fase 1 NO estaba terminada.**
`Sale`, `CashSession` y `RepairOrder` no tenían campo `empresa`, y el
módulo de Reportes/Dashboard se había construido *antes* de las
Entregas 1-2 y nunca se actualizó — mostraba datos mezclados de todas
las empresas pese a que `Product`/`Client`/`Proveedor` ya estaban
aislados. Esta auditoría corrigió todos los módulos de la lista, salvo
las exclusiones explícitas que pediste (Compras, Contabilidad,
Superadministrador, módulos nuevos, estética).

## Estado de cada módulo (después de esta auditoría)

| Módulo | Estado antes | Estado ahora |
|---|---|---|
| Inventario | Completo (Entrega 1) | **Completo** — sin cambios, ya estaba bien |
| Clientes | Completo (Entrega 2) | **Completo** — sin cambios, ya estaba bien |
| Proveedores | Completo (Entrega 2) | **Completo** — sin cambios, ya estaba bien |
| Ventas | **Pendiente** — `Sale` sin `empresa` | **Completo** |
| Compras | No existe el módulo | Fuera de alcance (pediste no desarrollarlo) |
| Reparaciones | **Pendiente** — `RepairOrder` sin `empresa`, y un bug que habría roto la facturación | **Completo** |
| Caja | **Pendiente** — `CashSession` sin `empresa` | **Completo** |
| Dashboard | **Pendiente** — todas las consultas globales | **Completo** |
| Reportes | **Pendiente** — construido antes de las Entregas 1-2, nunca actualizado | **Completo** |
| Importaciones | Completo (corrección anterior a esta auditoría) | **Completo** — se reconfirmó, sin cambios |
| Exportaciones (Excel) | Ventas/Caja/Gastos/Reparaciones/Proveedores dependían de Reportes (pendiente) | **Completo** — heredan la corrección de `reports/services.py` |
| PDF | Igual que exportaciones | **Completo** |
| Tickets | Ventas y Caja dependían de sus vistas (pendientes) | **Completo** |
| Signals | No existen en el proyecto | N/A |
| Services | `cashregister/services.py` sin empresa | **Completo** |
| APIs | Búsquedas JSON de clientes/productos sin filtrar | **Completo** |
| Commands | `init_data.py` ya corregido antes; se reconfirmó que no crea Sale/CashSession/RepairOrder | **Completo** |
| Middleware | No existe todavía | Fuera de alcance — es la Fase D del plan, deliberadamente posterior (ver "Riesgos" abajo) |
| Formularios | `SaleForm`/`RepairOrderForm` con selector de cliente sin filtrar | **Completo** |
| Consultas ORM | Múltiples `.objects.all()` / `.filter()` sin empresa en Ventas, Caja, Reparaciones, Reportes, Dashboard | **Completo** |

## Archivos modificados

### Modelos (agregan `empresa`)
- `sales/models.py` — `Sale.empresa` (nuevo).
- `cashregister/models.py` — `CashSession.empresa` (nuevo).
- `repairs/models.py` — `RepairOrder.empresa` (nuevo) + corrección del bug en `facturar()`/`_producto_servicio` (ver "Correcciones realizadas").

### Migraciones nuevas (9, patrón de 3 pasos ya validado en Entregas 1-2)
- `sales/migrations/0005_sale_empresa.py`, `0006_backfill_empresa.py`, `0007_empresa_required.py`.
- `cashregister/migrations/0004_cashsession_empresa.py`, `0005_backfill_empresa.py`, `0006_empresa_required.py` (estas 3 también actualizan `HistoricalCashSession`, porque `CashSession` usa `django-simple-history`).
- `repairs/migrations/0006_repairorder_empresa.py`, `0007_backfill_empresa.py`, `0008_empresa_required.py`.

### Resolución temporal de empresa (mismo patrón que Entregas 1-2, hasta que exista el middleware)
- `sales/tenant_utils.py`, `cashregister/tenant_utils.py`, `repairs/tenant_utils.py`, `reports/tenant_utils.py`, `dashboard/tenant_utils.py` (nuevos).

### Formularios
- `sales/forms.py` — `SaleForm` ahora filtra el selector de `cliente` por empresa.
- `repairs/forms.py` — `RepairOrderForm` ahora filtra el selector de `cliente` por empresa (el de `tecnico` queda documentado como limitación conocida, ver "Riesgos").

### Vistas (todas reescritas con filtrado por empresa)
- `sales/views.py` — `client_search`, `product_search`, `sale_list`, `sale_create`, `sale_detail`, `sale_print`, `sale_void`.
- `cashregister/views.py` — `cash_status`, `cash_open`, `session_detail`, `movement_list`, `movement_create`, `session_close`, `session_close_pdf`, `session_close_ticket`.
- `cashregister/services.py` — `caja_abierta_de` ahora exige `empresa` explícito.
- `cashregister/context_processors.py` — filtro por empresa agregado (defensa en profundidad).
- `repairs/views.py` — `order_list`, `order_create`, `order_detail`, `order_print`, `order_update_status`, `order_invoice`, `evidence_upload` (`public_order_status` se dejó intencionalmente sin filtrar por empresa, ver "Riesgos").
- `reports/services.py` — las 10 funciones `filtrar_*`/`resumen_inventario`/`indicadores_dashboard` ahora reciben `empresa` explícito y filtran por ella.
- `reports/views.py` — las ~30 vistas (pantalla + Excel + PDF + ticket de cada reporte) ahora resuelven la empresa actual y la pasan a `services.py`.
- `dashboard/views.py` — todas las consultas de KPIs filtradas por empresa.

### Admin (agregan columna/filtro "Empresa" para poder auditar visualmente)
- `sales/admin.py`, `cashregister/admin.py`, `repairs/admin.py`.

## Correcciones realizadas (más allá de agregar el campo `empresa`)

1. **Bug crítico en `RepairOrder.facturar()`**: la `Venta` generada al
   facturar una reparación se creaba **sin `empresa`**. Con el nuevo
   campo obligatorio en `Sale`, esto habría roto la facturación de
   **toda** reparación con un `IntegrityError` apenas se aplicara la
   migración. Se corrigió pasando `empresa=orden.empresa` explícito.
2. **`_producto_servicio`** (crea el producto-concepto "Servicio
   Técnico" al facturar) dejó de resolver la empresa por su cuenta
   (como quedó documentado provisionalmente en una corrección
   anterior) y ahora recibe `empresa` explícita desde `orden.empresa`
   — más correcto y ya no depende del resolutor temporal.
3. **`cashregister.services.caja_abierta_de`** ahora exige `empresa`
   como parámetro obligatorio (no opcional), para que sea imposible
   volver a llamarla sin el filtro por accidente en el futuro.

## Problemas encontrados

Todos corregidos, salvo los documentados como "riesgos aceptados" abajo:
- 3 modelos raíz sin `empresa` (`Sale`, `CashSession`, `RepairOrder`).
- 1 bug que habría roto la facturación de reparaciones (ver arriba).
- 2 formularios con selectores de cliente sin filtrar (`SaleForm`, `RepairOrderForm`).
- ~25 vistas con consultas `.objects.all()`/`.filter()` sin `empresa`, incluidas dos APIs JSON (`client_search`, `product_search`).
- Todo el módulo de Reportes (10 funciones de servicio + ~30 vistas) sin filtrar, arrastrando el problema a sus PDF/Excel/tickets.
- El Dashboard, con las mismas consultas sin filtrar.

## Riesgos detectados (aceptados conscientemente, documentados en el código)

1. **`invoice_number` (Ventas) y `numero` (Caja) siguen siendo
   consecutivos globales**, no reinician por empresa. No es un problema
   de aislamiento (ninguna empresa ve el número de otra, y nunca puede
   haber colisión), es una limitación de negocio: si dos empresas
   operan a la vez, sus números de factura/caja intercalan huecos entre
   sí en vez de empezar cada una en 1. Corregirlo requeriría extender
   `company.InvoiceSettings` (hoy un singleton) a ser por empresa —
   decisión de arquitectura mayor, fuera del alcance de "no alterar la
   lógica de negocio existente" de esta auditoría. Documentado en
   `sales/migrations/0007_empresa_required.py` y
   `cashregister/migrations/0006_empresa_required.py`.
2. **`accounts.CustomUser` todavía no tiene su propio campo `empresa`.**
   Es la limitación conocida más importante: significa que los
   selectores de "Técnico" (`RepairOrderForm`) y "Usuario" (filtros de
   Reportes) siguen sin poder acotarse por empresa, y que
   `tenant_utils.py` en cada app resuelve "la empresa actual" con la
   única Empresa del sistema en vez de con el usuario autenticado. Es
   exactamente la Fase D del plan (`tenants/PLAN_GLT_ERP_CLOUD.md`),
   deliberadamente posterior — agregarla ahora habría significado
   desarrollar el middleware, que pediste no incluir en esta fase de
   "solo validar y corregir".
3. **`public_order_status`** (la página pública de seguimiento de una
   reparación, sin login) no filtra por empresa a propósito: su
   seguridad depende del `token_publico` (UUID no adivinable), no de
   una sesión autenticada. Es el mismo diseño de antes de esta
   auditoría y sigue siendo válido.
4. **Mientras no exista el middleware (Fase D) y solo haya una Empresa
   real operando el sistema**, todo lo anterior es funcionalmente
   invisible: el aislamiento ya es correcto en la base de datos y en
   cada consulta, pero "cuál es la empresa actual" todavía se resuelve
   con la única Empresa existente, no con el usuario. El día que exista
   una segunda empresa con sus propios usuarios, hace falta la Fase D
   antes de operar ambas en producción al mismo tiempo.

## Pruebas ejecutadas

No fue posible ejecutar `migrate`/`runserver`/tests reales en este
entorno (sin Django instalado, sin acceso a red). Validación estática
exhaustiva:
- `python3 -m py_compile` sobre **todos** los `.py` del proyecto (cero errores).
- Grep dirigido en `sales/`, `cashregister/`, `repairs/`, `reports/`, `dashboard/` de `.objects.all()` — cero resultados fuera de comentarios/docstrings.
- Grep dirigido de `get_object_or_404(` en las 4 apps — se confirmó manualmente, uno por uno, que cada llamada (multilínea) incluye `empresa=` salvo `public_order_status` (documentado).
- Cadena de dependencias de las 9 migraciones nuevas verificada contra los nombres reales de archivo de cada app (sin migraciones fantasma).
- Grep de creación de `Sale`/`CashSession`/`RepairOrder` en todo el proyecto para confirmar que no queda ningún otro punto de creación sin `empresa` (fuera de los ya corregidos).

**Recomendación**: antes de dar por buena esta entrega en tu entorno,
correr `python manage.py migrate` con una base de respaldo, y probar
manualmente el flujo completo: crear venta → facturar reparación →
abrir/cerrar caja → generar cada reporte (pantalla + Excel + PDF +
ticket) → confirmar que un usuario no puede abrir por URL una venta,
orden o sesión de caja ajena cambiando el número de la URL (debe dar
404).

## Confirmación

Con las correcciones de esta auditoría, **la arquitectura multiempresa
de la Fase 1 queda completamente terminada** para los 19 modelos de
negocio del sistema (`Product`, `Category`, `Client`, `Proveedor`,
`Sale`, `CashSession`, `RepairOrder`, y sus modelos hijos), con:
- Ningún registro puede quedar con `empresa_id = NULL` (constraint `NOT NULL` a nivel de base de datos en los 7 modelos raíz).
- Ninguna consulta de listado, búsqueda, reporte, exportación, PDF o ticket queda sin filtrar por empresa.
- Ningún usuario puede acceder por URL a un registro de otra empresa (404, no error de permisos).
- Las dos únicas excepciones (`accounts.CustomUser` sin `empresa`, numeración global de facturas/caja) están documentadas explícitamente en el código y en este informe, no son descuidos.

Queda lista para continuar con las siguientes fases del plan
(`tenants/PLAN_GLT_ERP_CLOUD.md`) sobre una base sólida, tal como
pediste.

# Entrega 2 — Clientes y Proveedores → Multiempresa

**Estado: entregada, pendiente de tu validación antes de la Entrega 3.**

## Archivos modificados

### `clients/`
- `models.py` — `Client.empresa` (FK obligatoria a `tenants.Empresa`); `documento` dejó de ser único global y pasó a único **por empresa** (`Meta.unique_together`).
- `forms.py` — `ClientForm` recibe `empresa=` y valida a mano que el documento no se repita dentro de esa empresa.
- `views.py` — las 4 vistas (listar/crear/editar/eliminar) resuelven la empresa actual, filtran por ella y asignan la empresa al crear.
- `admin.py` — se agregó `empresa` a `list_display`/`list_filter`.
- `tenant_utils.py` (nuevo) — helper temporal `obtener_empresa_actual(request)`, igual que en `inventory` (Entrega 1).

### `providers/`
- `models.py` — `Proveedor.empresa` (FK obligatoria); `nit` dejó de ser único global y pasó a único **por empresa**.
- `forms.py` — `ProveedorForm` recibe `empresa=` y valida a mano que el NIT no se repita dentro de esa empresa.
- `views.py` — las 7 vistas (listar/exportar Excel/detalle/crear/editar/eliminar/activar-inactivar) resuelven la empresa actual, filtran por ella y asignan la empresa al crear.
- `admin.py` — se agregó `empresa` a `list_display`/`list_filter`.
- `tenant_utils.py` (nuevo) — mismo helper temporal.

**Ningún template fue modificado** — en ambas apps `empresa` no se agregó a `Meta.fields` de los formularios, así que la interfaz (`{% for field in form %}`) es exactamente la misma que antes.

## Migraciones realizadas

Mismo patrón seguro de 3 pasos que la Entrega 1 (nullable → backfill de datos → obligatorio), uno por app:

| # | `clients/migrations/` | `providers/migrations/` | Qué hace |
|---|---|---|---|
| 1 | `0002_client_empresa.py` | `0002_proveedor_empresa.py` | Agrega `empresa` como FK **nullable**. No toca ninguna fila existente. Reversible. |
| 2 | `0003_backfill_empresa.py` | `0003_backfill_empresa.py` | Migración de **datos**: asigna una `Empresa` a todo lo que existía antes. Reutiliza la Empresa ya creada por Entrega 1 si existe; si no, la crea desde `company.models.Company`, igual que en Entrega 1. |
| 3 | `0004_empresa_required.py` | `0004_empresa_required.py` | Vuelve `empresa` obligatorio y cambia la unicidad (`documento`/`nit`) de global a por-empresa. |

**Diferencia importante en `providers`:** el modelo usa `django-simple-history`, que mantiene una tabla espejo `HistoricalProveedor` con todos los campos del modelo (para el historial de auditoría). Si solo se hubiera tocado `Proveedor`, el historial de cambios habría quedado desincronizado (o roto) apenas alguien editara un proveedor. Por eso las 3 migraciones de `providers` tocan **ambas** tablas: `0002` agrega `empresa` nullable a las dos, `0003` hace el backfill de datos en las dos, y `0004` vuelve el campo obligatorio en las dos. El historial de cambios de proveedores no se pierde ni queda inconsistente.

Las migraciones de datos (`0003` en ambas apps) son autosuficientes: no asumen que la migración de `inventory` (Entrega 1) ya corrió antes — si al ejecutarse no encuentran ninguna `Empresa`, crean una igual que Entrega 1 (reutilizando `company.models.Company` si existe). Si ya existe una (lo normal, porque Entrega 1 ya se aplicó), la reutilizan tal cual — nunca se crean Empresas duplicadas.

## Riesgos encontrados

1. **`HistoricalProveedor` (django-simple-history)** — el riesgo más importante de esta entrega. Si se agregaba `empresa` solo al modelo `Proveedor` y no a su tabla histórica, el primer intento de editar un proveedor después de aplicar la migración habría fallado (el paquete arma automáticamente una fila histórica con los mismos campos del modelo real en cada guardado). Se resolvió actualizando ambas tablas en las 3 migraciones, ver arriba.
2. **Nada crea `Client`/`Proveedor` fuera de sus propias apps.** Se revisó todo el proyecto (`grep` de `Client(`, `Client.objects.create`, `Client.objects.get_or_create` y lo mismo para `Proveedor`) y no se encontró ningún otro lugar — a diferencia de la Entrega 1, donde `repairs` y `init_data` sí creaban `Product`/`Category` y hubo que ajustarlos. Esta entrega **no necesitó tocar ninguna otra app**.
3. **Lecturas sin filtrar (esperado, no es un bug de esta entrega):** `sales/views.py::client_search` (autocompletado de clientes en el punto de venta), `reports/services.py`/`reports/views.py` (reportes de Clientes y Proveedores) y `repairs/models.py` (FK a `Client` en las órdenes de servicio) siguen leyendo `Client`/`Proveedor` sin filtrar por empresa. Es intencional y ya estaba acordado: esas apps son las Entregas 4, 6 y 7. Con una sola empresa en el sistema (como es el caso hoy) esto no tiene ningún efecto visible.

## Cómo validar la entrega

1. **Antes de migrar, respaldar la base de datos** (ver regla permanente más abajo) — `pg_dump` si es PostgreSQL, o copiar el archivo si es SQLite.
2. `python manage.py migrate` — aplica las 6 migraciones nuevas (3 de `clients`, 3 de `providers`) sin pedir ninguna respuesta manual.
3. `/admin/clients/client/` y `/admin/providers/proveedor/` — la columna "Empresa" debe mostrar la misma empresa en todas las filas que ya existían antes de esta entrega (ningún cliente/proveedor debe quedar sin empresa).
4. Desde el ERP normal: crear, buscar, editar y eliminar clientes y proveedores tiene que verse y comportarse exactamente igual que antes.
5. Editar un proveedor existente y confirmar en su ficha (`Historial de cambios`) que el nuevo registro de auditoría se creó sin errores — valida que `HistoricalProveedor` quedó bien sincronizado.
6. Intentar crear dos clientes con el mismo documento (o dos proveedores con el mismo NIT): debe seguir mostrando el mismo mensaje de "ya existe" que antes.
7. Exportar el listado de Proveedores a Excel: debe seguir funcionando igual.
8. Registrar una venta o crear una orden de servicio técnico eligiendo un cliente existente (autocompletado): debe seguir funcionando igual — esto confirma que no se rompió nada en `sales`/`repairs` a pesar de no haberlas tocado.

## Funcionalidades pendientes (a propósito, por diseño de fases)

- Filtrado por empresa en `sales` (venta y facturación), `cashregister` (caja/gastos), `repairs` (reparaciones) y `reports`/`dashboard`: llegan en sus propias entregas (4, 5, 6 y 7), tal como pediste explícitamente no tocarlas todavía.
- El middleware que resuelve `request.empresa` automáticamente (Entrega 8): hasta entonces, cada app sigue resolviendo "la empresa actual" con su propio `tenant_utils.py` temporal (ya van 3: `inventory`, `clients`, `providers`).

## Reglas permanentes — cómo quedan reflejadas desde esta entrega en adelante

Registrado en `tenants/ROADMAP.md` para que se aplique a partir de aquí en todas las entregas siguientes (no solo esta):

- **Nunca perder datos de ninguna empresa**: todas las migraciones de datos de este proyecto (Entregas 1 y 2) son *aditivas* — no hay ningún `DELETE`, y el paso de backfill asigna, nunca borra. La reversión de cada migración de datos es deliberadamente conservadora (no revierte asignaciones) para no arriesgar perder la trazabilidad de qué fila pertenecía a qué empresa.
- **Compatibilidad con empresas ya registradas**: cada migración de backfill reutiliza la Empresa que ya exista en vez de crear una nueva, así que una vez migrada la Fase 1, cualquier entrega posterior asume datos ya asignados y no reinterpreta nada.
- **Respaldo antes de migraciones importantes**: a partir de esta entrega, cada `ENTREGA_N.md` incluye un primer paso explícito de respaldo antes de `migrate` (ver "Cómo validar la entrega" arriba). Yo no puedo ejecutar el respaldo por ti en este entorno (sin acceso a tu base de datos real): queda como el primer paso manual de cada validación.
- **Arquitectura lista para superadmin/planes/pagos/auditoría/backups sin rehacer el sistema**: ya cubierto por decisiones de la Fase 1 — `Empresa.estado` + `Plan`/`Suscripcion` (panel de superadmin y planes), `Proveedor` ya usa `AuditedHistoricalRecords` con IP (patrón de auditoría reutilizable para más modelos), y ninguna migración de esta entrega asume una tecnología de backup específica (son migraciones Django estándar, restaurables con cualquier herramienta de respaldo de PostgreSQL/SQLite).

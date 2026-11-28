# Entrega 1 — Inventario (Category, Product) → Multiempresa

**Estado: entregada, pendiente de tu validación antes de la Entrega 2.**

## Alcance real vs. lo solicitado

Se pidió `Product`, `Category`, `Brand` y `Unit`. En el código de este
proyecto **no existen** `Brand` ni `Unit` como modelos separados:
- `marca` y `modelo` son campos de texto libre dentro de `Product`
  (`inventory/models.py`), no catálogos aparte.
- No hay un modelo de unidad de medida; el sistema siempre maneja
  unidades enteras.

Siguiendo la regla de "no romper/no inventar", no se crearon esos dos
modelos de la nada — se aplicó el aislamiento por empresa a los dos
modelos que sí existen: `Category` y `Product`.

## Cambios por archivo

### `inventory/models.py`
- `Category.empresa` y `Product.empresa`: `ForeignKey('tenants.Empresa', on_delete=CASCADE)`, obligatorio.
- `Category.nombre` y `Product.codigo`: ya no son únicos de forma global;
  ahora la unicidad es **por empresa** (`Meta.unique_together`). Dos
  empresas distintas ya pueden tener, cada una, una categoría "Accesorios"
  o un producto con código "P001".

### `inventory/migrations/0002, 0003, 0004` (los 3 pasos seguros)
1. `0002`: agrega `empresa` como FK **nullable** — no toca ninguna fila
   existente, migración instantánea y 100% reversible.
2. `0003`: migración de **datos** (no de esquema) — asigna una `Empresa`
   a todo lo que existía antes. Si no hay ninguna `Empresa` todavía, la
   crea reutilizando los datos de `company.models.Company` (tu
   Configuración de Empresa actual), para no perder esa información.
3. `0004`: recién ahí vuelve `empresa` obligatorio y cambia la unicidad
   de global a por-empresa. Es seguro porque corre después de que `0003`
   garantizó que ninguna fila quedó sin empresa.

### `inventory/tenant_utils.py` (nuevo)
Función temporal `obtener_empresa_actual(request)`. Hasta que exista el
middleware (Entrega 8) y `CustomUser.empresa`, resuelve la única `Empresa`
del sistema. Documentado como la pieza que la Entrega 8 reemplaza — un
cambio de una línea, aislado a este archivo.

### `inventory/forms.py`
`CategoryForm`/`ProductForm` reciben `empresa=` y validan a mano que
nombre/código no se repitan *dentro de esa empresa* (Django no lo hace
solo porque `empresa` no es un campo visible del formulario — así se
mantiene la interfaz sin cambios, como pide la regla). El selector de
categoría en `ProductForm` también quedó filtrado por empresa.

### `inventory/views.py`
Las 8 vistas (listar/crear/editar/eliminar × Producto/Categoría) ahora:
1. Resuelven `empresa = obtener_empresa_actual(request)`.
2. Filtran cualquier listado por `empresa=empresa`.
3. Al crear, asignan esa empresa al nuevo registro.
4. Al editar/eliminar, buscan el objeto con `get_object_or_404(Model, pk=pk, empresa=empresa)`
   — no solo por `pk`. Esto es lo que garantiza que, aunque alguien
   cambie el número en la URL, sea imposible tocar un producto de otra
   empresa (404, no un error de permisos que confirme que existe).

### `inventory/admin.py`
Se agregó `empresa` a `list_display`/`list_filter` en ambos admin, para
poder verificar visualmente el aislamiento desde `/admin/`.

## Cambios fuera de `inventory` (excepción justificada a "una app por entrega")

Se encontraron **dos lugares fuera de `inventory`** que crean filas de
`Category`/`Product` directamente (no solo las leen). Como `empresa` ahora
es obligatorio, dejarlos sin tocar habría roto una funcionalidad que hoy
funciona (justo lo que la regla #1 prohíbe) la primera vez que se
ejecutaran después de esta migración:

1. **`accounts/management/commands/init_data.py`** — crea las 3 categorías
   de ejemplo. Se le agregó resolver la empresa actual y pasarla al
   `get_or_create`. No cambia nada de lo que el comando crea ni su salida
   por consola, solo evita que truene.
2. **`repairs/models.py::_producto_servicio`** — función interna que usa
   `facturar reparación` para crear (una sola vez) el producto-concepto
   "Servicio Técnico" con el que se factura la mano de obra/repuestos sin
   catálogo. **Esta es la más importante de las dos**: si no se corrige,
   facturar cualquier reparación se rompe apenas se aplique esta entrega.
   Se le agregó la misma resolución temporal de empresa que usa
   `inventory/tenant_utils.py` (documentado en el propio código,
   referenciando que en la Entrega 6 se reemplazará por
   `orden.empresa`).

Ninguno de los dos cambios altera el comportamiento visible de esas apps
hoy (con una sola empresa en el sistema, se comportan exactamente igual
que antes) — solo evitan una regresión conocida.

## Qué queda pendiente a propósito (para las siguientes entregas)

- `sales/views.py` (búsqueda de productos del punto de venta),
  `reports/services.py`/`reports/views.py` (reportes de inventario) y
  `dashboard/views.py` **todavía leen `Product`/`Category` sin filtrar por
  empresa**. Es intencional: esas apps son las Entregas 4 y 7. Con una
  sola empresa en el sistema (como hoy) esto no tiene ningún efecto
  visible; el filtrado se completa cuando le toque a cada app.

## Cómo probarlo

1. `python manage.py migrate` (aplica las 3 migraciones de `inventory` en
   orden; si ya tenías productos/categorías cargados, quedan asignados
   automáticamente a una Empresa creada a partir de tu Configuración de
   Empresa actual).
2. `/admin/tenants/empresa/` — confirmar que existe (al menos) una
   Empresa, con los datos que ya tenías en Configuración de Empresa.
3. `/admin/inventory/product/` y `/admin/inventory/category/` — la
   columna "Empresa" debe mostrar esa misma empresa en todas las filas.
4. Desde el ERP normal (`/inventario/`): crear, editar, buscar y eliminar
   productos y categorías tiene que verse y comportarse exactamente igual
   que antes (regla "no modificar la interfaz existente").
5. Intentar crear dos categorías con el mismo nombre (o dos productos con
   el mismo código) dentro de la misma empresa: debe seguir mostrando el
   mismo mensaje de error de "ya existe" que antes.
6. Facturar una reparación (`Servicio Técnico → una orden → Facturar`):
   tiene que seguir funcionando igual que antes de esta entrega.
7. `python manage.py init_data`: debe seguir corriendo sin errores.

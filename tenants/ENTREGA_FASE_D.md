# Fase D — Middleware multiempresa, gate de licencia y módulos por rol

**Estado: entregada y probada de punta a punta.**

## Resumen

Tres piezas, tal como aprobaste:

1. `tenants.middleware.EmpresaMiddleware`, que resuelve `request.empresa`
   en cada request y reemplaza la resolución temporal de los
   `tenant_utils.py` de cada app.
2. El gate de licencia vencida: login siempre permitido, pantalla
   informativa si la suscripción está vencida, Superadministrador exento.
3. El decorador `core.modulos.requiere_modulo()`, aplicado a la vista
   principal de cada módulo, más el ocultamiento del menú lateral según
   los módulos activos de cada empresa.

## 1. Middleware `request.empresa`

### `tenants/middleware.py` (nuevo)
`EmpresaMiddleware` hace tres cosas en cada request, en este orden:

1. Si el usuario es el Superadministrador de la plataforma
   (`is_superuser=True` y `empresa=None`), y la URL no es
   `/superadmin/`, `/admin/`, `/cuentas/` ni estáticos, lo redirige a
   `platform_admin:dashboard`. Nunca debe terminar viendo (ni con datos
   vacíos) la pantalla de una empresa puntual.
2. Para cualquier otro usuario autenticado, deja `request.empresa =
   user.empresa`.
3. Si esa empresa existe, aplica el gate de licencia vencida (punto 2
   más abajo).

Se registró en `MIDDLEWARE` justo después de
`AuthenticationMiddleware` (necesita `request.user`) y antes de
`HistoryRequestMiddleware`/`MessageMiddleware`, para que una
redirección de este middleware no deje mensajes o historial a medias
de una vista que nunca llegó a ejecutarse.

### Los 8 `tenant_utils.py` (inventory, clients, providers, sales,
cashregister, repairs, reports, dashboard)

Cada uno pasó de `return Empresa.objects.order_by('id').first()` (ciego
a quién había iniciado sesión) a `return request.empresa` — el cambio
de una línea por archivo que prometía el plan. Se conservó la función
`obtener_empresa_actual(request)` en cada app (en vez de borrarla y
tocar cada vista que la llama): **ninguna vista de ninguna app tuvo que
cambiar una sola línea** para pasar de la resolución temporal a la real
del middleware.

## 2. Gate de licencia vencida

### Política implementada (la que confirmaste)
- El login nunca se bloquea.
- Ya autenticado, se revisa la última `Suscripcion` de la empresa.
- Si está vencida: pantalla informativa (`/licencia/vencida/`,
  `tenants/licencia_vencida.html`) indicando que debe contactar al
  administrador del servicio. No hay botones a ningún otro módulo, solo
  "Cerrar sesión".
- No se borra nada ni se cierra la sesión; solo se bloquea el acceso a
  los módulos mientras dure.
- El Superadministrador no pasa por esta regla en absoluto (no
  pertenece a ninguna empresa, así que no tiene licencia que vencer).

### Qué cuenta como "vencida"
- La suscripción con `estado=vencida` explícitamente, **o**
- Una suscripción `prueba`/`activa` cuya `fecha_fin` ya pasó, aunque
  todavía nadie la haya marcado como vencida — el propio middleware la
  corrige en la base de datos la primera vez que la detecta (de forma
  idempotente: la segunda vez ya no vuelve a escribir nada), para que
  el dashboard del Superadministrador ("licencias por vencer") siempre
  refleje la realidad sin depender de una tarea programada aparte.
- Una empresa **sin ninguna suscripción asignada** no se considera
  "vencida" — es un estado distinto (empresa recién creada sin plan
  elegido) y quedó fuera del alcance de esta política tal como la
  describiste. Ver el apartado de "Qué no se tocó" más abajo.

### `tenants/views.py`, `tenants/urls.py`, `templates/tenants/licencia_vencida.html`
Vista y plantilla nuevas, montadas en `/licencia/vencida/`.

## 3. Decorador `requiere_modulo()` y menú por módulo

### `core/modulos.py` (nuevo)
- `requiere_modulo(codigo_modulo)`: decorador de vista. Si la empresa
  del usuario no tiene ese módulo activo (`platform_admin.EmpresaModulo`),
  responde `403` con un mensaje. Si el usuario no tiene empresa (el
  Superadministrador), lo deja pasar sin más — este decorador protege
  el acceso *de una empresa* a sus módulos contratados, no es un
  control de la plataforma en sí.
- `modulos_activos_codigos(request)`: helper que devuelve el conjunto de
  códigos activos, usado por el decorador y por el context processor
  de abajo.

Se puso en `core` y no en `platform_admin` a propósito: así ninguna app
de negocio (`inventory`, `sales`, etc.) depende de la app de
administración de la plataforma — la dependencia va en un solo sentido.

### Vistas decoradas
Se aplicó `@requiere_modulo(codigo)` a la vista principal de cada
sección (la que ya estaba enlazada desde el menú lateral):

| App | Vista | Código de módulo |
|---|---|---|
| inventory | `product_list` | `inventario` |
| sales | `sale_list` | `ventas` |
| repairs | `order_list` | `reparaciones` |
| clients | `client_list` | `clientes` |
| providers | `provider_list` | `proveedores` |
| cashregister | `cash_status`, `cash_open` | `caja` |
| reports | `index` | `reportes` |

**Nota importante de alcance**: se decoró la vista de entrada de cada
sección, no cada vista individual (crear/editar/eliminar/exportar) de
esas apps. Hoy eso alcanza para el objetivo pedido — nadie llega a esas
pantallas internas sin pasar antes por la de entrada, y el menú ya las
oculta — pero si quieres blindar también el acceso directo por URL a
una pantalla interna de un módulo desactivado (por ejemplo,
`/inventario/productos/5/editar/` tecleado a mano), eso queda como un
paso adicional, no incluido en este pulido.

### Menú lateral (`templates/base.html`) + `core/context_processors.py`
`modulos_context` expone `modulos_activos_codigos` a todos los
templates; cada enlace del sidebar que corresponde a un módulo
(Ventas, Servicio Técnico, Inventario, Clientes, Proveedores, Caja,
Reportes) ahora se envuelve además en `{% if 'código' in
modulos_activos_codigos %}`. "Usuarios" y "Configuración de Empresa" no
se tocaron: son pantallas de administración, no módulos del catálogo.

### El módulo "Reparaciones" no existía en el catálogo
Al revisar el catálogo de módulos (`platform_admin.Modulo`, poblado por
`seed_modulos`) para mapear cada enlace del menú a un código, no había
ninguno para la sección "Servicio Técnico" (`repairs`) — un vacío de
datos, no algo que tocara esta fase, pero sin arreglarlo el menú-por-módulo
quedaba incompleto para esa sección. Se agregó `('reparaciones',
'Reparaciones', 'bi-tools')` a `MODULOS_BASE` en `seed_modulos.py`.

## Migración de backfill — para no romper el ERP que ya funciona

Este es el punto más delicado de la fase, así que va aparte:
`platform_admin.Modulo`/`EmpresaModulo` son tablas de la Fase A que,
hasta ahora, **ninguna empresa tenía pobladas** — ni siquiera la que ya
existía y opera con normalidad desde antes de la Fase C. Si el menú
empezaba a ocultar secciones según módulos activos sin más, esa empresa
se hubiera quedado de un día para otro sin ver nada — justo lo que la
regla del proyecto prohíbe.

`platform_admin/migrations/0002_backfill_modulos_empresas_existentes.py`
resuelve esto: a toda `Empresa` que hoy tenga **cero** filas de
`EmpresaModulo` (es decir, que el Superadministrador nunca ha tocado su
configuración de módulos desde el panel) se le activan exactamente los
7 módulos que ya le mostraba el menú (`inventario`, `ventas`, `caja`,
`clientes`, `proveedores`, `reparaciones`, `reportes`). A cualquier
empresa que ya tenga aunque sea una fila de `EmpresaModulo` —porque el
Superadministrador ya la configuró a propósito— esta migración no la
toca en absoluto, para respetar esa decisión explícita sea cual sea.

Se probó específicamente este escenario: se creó una empresa "antes" de
esta migración (simulando la que ya existía en el sistema), se
verificó que el backfill le activó los 7 módulos, y que su menú sigue
mostrando exactamente lo mismo que mostraba antes de esta fase.

## Qué no se tocó (a propósito)

- **Empresa sin ninguna suscripción asignada**: no se bloquea. La
  política que confirmaste habla de licencias que vencieron, no de la
  ausencia de un plan — una empresa recién creada sin plan elegido
  sigue entrando con normalidad hasta que se le asigne uno.
- **`Empresa.estado` (suspendida/cancelada)**: sigue sin tener ningún
  efecto de bloqueo real más allá de la etiqueta — esta fase gatilla
  únicamente sobre el estado de la *suscripción*, tal como describiste.
  Si quieres que suspender una empresa desde el panel también bloquee
  el acceso (hoy solo cambia una etiqueta visual), es un ajuste
  pequeño y aparte, no incluido aquí.
- **Vistas internas de cada módulo** (crear/editar/eliminar/exportar):
  ver la nota de alcance en la tabla de arriba.

## Cómo validar

1. `python manage.py migrate` (aplica el backfill de módulos sin pedir
   nada más).
2. Con un usuario de una empresa existente: el menú debe verse
   exactamente igual que antes de esta fase.
3. Iniciar sesión con el Superadministrador y visitar `/clientes/` (o
   cualquier URL de una empresa): debe redirigir a `/superadmin/`.
4. Desde el panel del Superadministrador, desactivar un módulo (por
   ejemplo "Clientes") para una empresa: su menú deja de mostrar ese
   enlace, y visitar `/clientes/` a mano da `403`.
5. Marcar la suscripción de una empresa como vencida (o esperar a que
   pase su `fecha_fin`): el siguiente request de cualquier usuario de
   esa empresa lo manda a `/licencia/vencida/`, sin cerrarle la sesión;
   el Superadministrador sigue entrando a `/superadmin/` sin problema.

Todo lo anterior se probó con el cliente de pruebas de Django antes de
esta entrega, incluyendo el escenario de no-regresión sobre una empresa
"preexistente" a la migración de backfill.

## Siguiente paso

Quedan abiertos, para cuando los quieras: catálogo de planes/módulos
dentro del panel, exportación a Excel del listado de empresas, vistas
de `ConsentimientoAceptado`/`AccesoSoporte`, el test suite automatizado,
y — si te interesa — extender `requiere_modulo` a las vistas internas de
cada módulo y/o dar efecto real a `Empresa.estado=suspendida`.

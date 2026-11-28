# Fase C — Panel del Superadministrador (GLT ERP Cloud)

**Estado: entregada y funcional. Probada de punta a punta (ver "Cómo
validar").**

## Resumen

Panel exclusivo en `/superadmin/` para administrar toda la plataforma
SaaS: alta de empresas (con su usuario administrador y contraseña
temporal, en una sola transacción), suspender/reactivar, asignar y
cambiar plan, activar/desactivar módulos por empresa, y un dashboard
con indicadores globales. No expone información operativa (ventas,
clientes, inventario) de ninguna empresa — solo administración de la
plataforma.

## Archivos nuevos

### `platform_admin/decorators.py`
`superadmin_required` (función) y `SuperadminRequiredMixin` (clase):
la única puerta de entrada a todo el panel. Comprueban
`request.user.es_superadmin_plataforma` — no simplemente `is_superuser`
ni simplemente "es admin de una empresa". Si falla, responde `403
Forbidden` (`PermissionDenied`), nunca deja pasar "por si acaso".

### `platform_admin/forms.py`
- `EmpresaForm`: alta/edición de la empresa. No incluye `estado` (se
  cambia solo con las acciones dedicadas de suspender/reactivar) ni
  `slug`/`fecha_creacion` (automáticos).
- `AdminUsuarioForm`: datos del usuario administrador que se crea junto
  con la empresa (solo se usa al crear, no al editar).
- `AsignarPlanForm` / `CambiarPlanForm`: plan inicial al crear, y
  asignar/cambiar plan desde la ficha de la empresa.
- `generar_password_temporal()`: contraseña aleatoria de 12 caracteres
  con `secrets` (criptográficamente segura, no `random`).

### `platform_admin/views.py`
- `dashboard`: indicadores globales (ver más abajo).
- `empresa_list`: listado con búsqueda (nombre comercial, razón social,
  NIT, correo, ciudad) y filtro por estado, paginado de a 20.
- `empresa_create`: **toda la creación ocurre dentro de un único
  `transaction.atomic()`** — empresa, usuario administrador (rol
  `admin`, contraseña temporal, `empresa` asignada), suscripción inicial
  (si se eligió un plan) y activación de los módulos que trae ese plan.
  Si cualquier paso falla, no queda nada a medias: ni la empresa, ni el
  usuario, ni la suscripción.
- `empresa_created`: pantalla de confirmación que muestra el usuario y
  la contraseña temporal **una sola vez** (se retira de la sesión al
  leerla — un segundo refresh o visita ya no la muestra).
- `empresa_detail`: ficha de la empresa — datos, plan/suscripción
  vigente, módulos activos, usuarios de esa empresa, auditoría reciente.
  Sin ventas/clientes/inventario.
- `empresa_update`: edita datos de la empresa (no toca estado ni plan).
- `empresa_suspender` / `empresa_reactivar`: cambian `estado`, nunca
  borran nada, y quedan registrados en `RegistroAuditoria`.
- `empresa_cambiar_plan`: cada cambio **crea una fila nueva** de
  `Suscripcion` — nunca edita la anterior, para conservar el historial
  completo de planes contratados (el modelo `Suscripcion` ya estaba
  diseñado así desde la Fase B/A; esta vista es la primera que lo usa).
- `empresa_modulos`: activa/desactiva módulos del catálogo
  (`platform_admin.Modulo`) puntualmente por empresa, independiente del
  plan.

Todas menos `empresa_created` registran la acción en
`platform_admin.models.RegistroAuditoria` (ya existía desde antes, sin
usarse todavía).

### `platform_admin/urls.py`
Monta todo bajo `platform_admin:` (namespace), incluido en
`erp_config/urls.py` como `path('superadmin/', include('platform_admin.urls'))`.

### `templates/platform_admin/*.html`
`base_superadmin.html` (sidebar/navbar propios, reutilizando
`static/css/styles.css` — mismas tarjetas KPI, mismos badges, mismo
look — pero sin el `company_context`/`cash_context` de las empresas
normales, porque el Superadministrador no pertenece a ninguna), y
`dashboard.html`, `empresa_list.html`, `empresa_form.html` (sirve para
crear y para editar), `empresa_created.html`, `empresa_detail.html`,
`empresa_cambiar_plan.html`, `empresa_modulos.html`.

## Archivos modificados

### `accounts/models.py` — se agregó `CustomUser.empresa`
Este es el cambio de fondo de esta entrega, y merece explicación: el
plan original (`tenants/PLAN_GLT_ERP_CLOUD.md`, sección 1.1) dejaba este
campo para la Fase D (middleware `request.empresa`). Pero la propia
Fase C lo necesita de forma imprescindible para dos de sus requisitos
obligatorios, tal cual los planteaste:

1. *"El panel del Superadministrador solo podrá ser utilizado por
   usuarios con `is_superuser=True` y `empresa=None`"* — no se puede
   verificar `empresa=None` sin que el campo exista.
2. *"Al crear una empresa, el sistema debe crear automáticamente... la
   asociación entre usuario y empresa"* — no hay dónde persistir esa
   asociación sin él.

Por eso se adelantó **únicamente esta columna** del plan de la Fase D:
el middleware en sí (que reemplazará los `tenant_utils.py` temporales de
cada app por `request.empresa`) sigue perteneciendo a la Fase D, sin
tocar. Se agregó también `CustomUser.es_superadmin_plataforma`
(`is_superuser and empresa is None`), que es lo único que consulta
`superadmin_required`.

Migraciones: `0003_customuser_empresa.py` (agrega el campo, nullable,
reversible) y `0004_backfill_empresa.py` (asigna la única `Empresa`
existente a los usuarios que ya existían y no son superusuarios; a los
superusuarios los deja con `empresa=None` a propósito). Mismo patrón de
2 pasos que usaron `clients`/`providers`/`sales`/etc., con la diferencia
de que aquí el campo **se queda nullable para siempre** — no hay un
paso 3 que lo vuelva obligatorio, porque el Superadministrador necesita
justamente lo contrario.

### `accounts/admin.py`
Se agregó `empresa` a `list_display`, `list_filter` y a los
`fieldsets` del admin de `CustomUser`, con `autocomplete_fields` para
no cargar un `<select>` con todas las empresas de golpe.

### `accounts/views.py`
`login_view` ahora redirige según el tipo de usuario: el
Superadministrador de la plataforma entra directo a
`platform_admin:dashboard` (no tiene datos de ninguna empresa que ver
en el dashboard normal); cualquier otro usuario sigue yendo a
`dashboard:index`, exactamente como antes.

### `dashboard/views.py`
Se agregó un guardia al principio de la vista: si por cualquier vía un
Superadministrador llega a `/` (dashboard normal), se le redirige a su
propio panel en vez de mostrarle KPIs de la primera empresa que
encuentre `tenant_utils.obtener_empresa_actual` (que no filtra por
usuario). Nadie más pierde ni gana acceso.

### `erp_config/urls.py`
Una línea: `path('superadmin/', include('platform_admin.urls'))`.

## Dashboard del Superadministrador — indicadores

- Empresas activas / suspendidas / en prueba (conteo directo por
  `estado`).
- Licencias próximas a vencer: se calcula la **última** `Suscripcion`
  de cada empresa (por fecha de creación) usando un `Subquery` —
  portátil entre PostgreSQL y SQLite (el proyecto corre en ambos según
  el entorno; `.distinct('campo')` de Django, que hubiera sido más
  directo, solo funciona en PostgreSQL) — y se filtran las que vencen
  en los próximos 15 días y siguen en estado prueba/activa.
- Usuarios registrados: `CustomUser` excluyendo superusuarios.
- Empresas creadas este mes: por `fecha_creacion >= inicio de mes`.
- Además: empresas más recientes y últimas acciones de auditoría, para
  tener contexto sin tener que entrar a cada empresa.

Deliberadamente **no** se muestra nada de ventas, clientes ni
inventario de ninguna empresa puntual.

## Decisiones técnicas — resumen de por qué

| Decisión | Por qué |
|---|---|
| `empresa` en `CustomUser` ahora y no en Fase D | Es un requisito obligatorio explícito de esta fase (ver arriba); sin él la regla de seguridad no se puede verificar. |
| Transacción única en `empresa_create` | Pedido explícito ("para evitar datos incompletos"); usa `transaction.atomic()` de Django, el mecanismo estándar. |
| Contraseña temporal se muestra una sola vez (sesión, no BD) | Evita dejarla en texto plano dando vueltas en algún modelo; si se pierde, se resetea como cualquier contraseña, desde `/superadmin/empresas/<id>/` → usuarios de la empresa, o desde `/admin/`. |
| Cambiar plan crea fila nueva de `Suscripcion` en vez de editar | El modelo ya se diseñó así en la Fase A/B para tener histórico; esta fase es la primera en usarlo desde una vista real. |
| Suspender/reactivar nunca borran nada | Piden explícitamente conservar histórico; además así el `RegistroAuditoria` puede registrar el estado anterior y el nuevo. |
| Módulos por empresa independientes del plan | El plan asigna un conjunto por defecto al crear/cambiar, pero pediste poder "activar o desactivar módulos por empresa" de forma puntual — el catálogo (`Modulo`) ya estaba pensado para ser escalable (agregar uno nuevo no toca código, solo una fila). |
| Base template propio (`base_superadmin.html`) en vez de extender `base.html` | `base.html` asume una empresa/tenant actual (sidebar de Ventas/Inventario/Reparaciones, `company_context`); el Superadministrador no tiene empresa. Se reutiliza el mismo `styles.css` y las mismas clases (`kpi-card`, badges, tablas) para que se vea consistente, sin arrastrar nada que no aplique. |

## Cómo crear una empresa desde el panel

1. Iniciar sesión con un usuario `is_superuser=True` y `empresa=None`
   (entra directo al panel).
2. `Empresas` → `Nueva empresa`.
3. Completar los datos de la empresa (nombre comercial y NIT son
   obligatorios), los datos del usuario administrador (usuario y
   nombres obligatorios) y, opcionalmente, el plan inicial.
4. Al guardar, la pantalla siguiente muestra **una sola vez** el
   usuario y la contraseña temporal del administrador — cópiala antes
   de salir de esa pantalla.

## Cómo se crea el usuario administrador

Automático, dentro del mismo paso anterior: rol `admin`, `empresa`
asignada a la nueva empresa, contraseña temporal aleatoria (12
caracteres). No hay un formulario separado para esto — es justamente el
requisito de "una única transacción" el que pediste.

## Cómo administrar planes y módulos

- **Plan**: desde la ficha de la empresa (`Empresas` → una empresa) →
  "Asignar / cambiar plan". Cada cambio queda en el historial; la ficha
  siempre muestra el vigente (el más reciente).
- **Módulos**: desde la misma ficha → "Administrar módulos". Casillas
  con los módulos disponibles del catálogo; se guardan con un solo
  clic. Para agregar un módulo nuevo al catálogo (no activarlo, sino
  que exista como opción), se hace desde
  `/admin/platform_admin/modulo/` — no requiere tocar código, por eso
  el enunciado lo pedía "escalable".

## Riesgos

Ninguno de ruptura para lo que ya existía:
- Los usuarios que ya tenían cuenta se les asignó automáticamente la
  única empresa existente en la migración de backfill; siguen entrando
  exactamente a las mismas pantallas que antes.
- El único usuario que cambia de destino al iniciar sesión es el que
  cumple *ambas* condiciones (`is_superuser=True` y `empresa=None`) —
  si hoy no existe ningún usuario así, nada cambia para nadie hasta que
  crees uno.
- `dashboard/views.py` gana un `if` al principio; ningún usuario normal
  pasa por esa rama.

## Cómo validar

1. `python manage.py migrate` (aplica `accounts.0003`/`0004`, y no
   toca ninguna otra app).
2. `python manage.py seed_modulos` y `python manage.py seed_planes` si
   no se han corrido antes (catálogo base de módulos y planes).
3. Crear un superusuario de prueba: `python manage.py createsuperuser`
   — al no asignarle empresa, cumple la regla del panel automáticamente.
4. Iniciar sesión con ese usuario → debe entrar directo a
   `/superadmin/` (no al dashboard normal).
5. Crear una empresa de prueba desde `Empresas → Nueva empresa`,
   confirmar que aparecen las credenciales una sola vez, y que un
   segundo ingreso a esa misma pantalla ya no las muestra.
6. Confirmar que un usuario con `role=admin` de una empresa (sin
   `is_superuser`) recibe `403` al visitar `/superadmin/` directamente,
   y que sigue entrando sin problema a su dashboard normal (`/`).
7. Desde la ficha de la empresa creada: suspender (el estado cambia a
   "Suspendida"), reactivar (vuelve a "Activa"), cambiar de plan
   (aparece como plan vigente, el anterior queda en el historial de
   `Suscripcion`), y activar/desactivar un módulo.

Todo lo anterior se probó de punta a punta con el cliente de pruebas de
Django antes de esta entrega (creación con transacción, contraseña de
un solo uso, bloqueo 403 a administradores de empresa, suspender/
reactivar, cambio de plan con historial, y activar/desactivar módulos).

## Pulido posterior a la entrega inicial

Tres ajustes puntuales, pedidos después de validar la primera entrega,
para dejar el panel completamente cerrado antes de la Fase D:

### 1. Restablecer contraseña de un administrador desde el panel
`views.empresa_usuario_resetear_password` (POST, botón de llave en cada
fila de "Usuarios de la empresa" dentro de `empresa_detail.html`):
genera una contraseña temporal con el mismo `generar_password_temporal()`
que ya se usaba al crear la empresa, la aplica con `set_password()` y
registra la acción en `RegistroAuditoria`. Solo admite resetear un
usuario que de verdad pertenece a esa empresa exacta
(`get_object_or_404(CustomUser, pk=user_id, empresa=empresa)`) — probado
que intentar resetear al Superadministrador o a un usuario de otra
empresa por URL da `404`, no `500` ni un reset silencioso equivocado.
La contraseña se muestra **una sola vez** en `empresa_usuario_password_reseteada.html`
(se retira de la sesión al leerla), igual que la de creación de empresa.

### 2. Historial completo de suscripciones
`views.empresa_suscripciones` + `empresa_suscripciones.html`: lista
**todas** las filas de `Suscripcion` de la empresa (antes solo se veía
la vigente en la ficha). Enlazado desde `empresa_detail.html` ("Ver
historial completo") y desde la propia pantalla de cambio de plan.

### 3. Evitar que una empresa quede sin módulos activos
`views._modulos_resultantes_vacios(plan, empresa=None)`: calcula si,
tras crear la empresa o cambiar de plan, quedaría sin ningún módulo
activo (uniendo los módulos que ya tenía activos —si los hay— con los
que traería el plan elegido). Se eligió **advertir y pedir confirmación
explícita** en vez de bloquear por completo, porque un plan sin módulos
configurados hoy es más un dato incompleto en el catálogo (ej. "Prueba
gratuita" no tiene módulos asignados en `seed_planes`) que una acción
que deba prohibirse sin salida: si el Superadministrador de verdad
quiere continuar así, puede, pero tiene que decirlo a propósito.

Aplica en dos puntos:
- `empresa_create`: si no se eligió plan, o el plan elegido no tiene
  módulos, la vista **no crea nada** y vuelve a mostrar el formulario
  (con los datos ya escritos conservados) con una alerta amarilla y una
  casilla "Entiendo que la empresa quedará sin ningún módulo activo y
  quiero continuar de todas formas". Sin marcarla, no hay forma de
  continuar.
- `empresa_cambiar_plan`: mismo mecanismo, pero comparando el plan
  nuevo **contra los módulos que la empresa ya tiene activos** (si la
  empresa ya tenía módulos activos y el plan nuevo no aporta ninguno
  pero tampoco se los quita, no hace falta advertir — solo se advierte
  si el resultado final sería cero).

Deliberadamente **no** se tocó `empresa_modulos` (activar/desactivar
módulos manualmente): ese control ya es una acción explícita y puntual
módulo por módulo del Superadministrador, fuera del alcance de "al
crearla o cambiar de plan" que pediste para este pulido.

### Qué no se tocó en este pulido (a propósito)
Catálogo de planes/módulos dentro del panel, exportación a Excel,
vistas de `ConsentimientoAceptado`/`AccesoSoporte`, y el test suite
automatizado — quedan para cuando los pidas explícitamente.

## Cómo validar el pulido

1. Desde la ficha de una empresa → botón de llave junto a un usuario →
   confirmar → la pantalla siguiente muestra la contraseña temporal una
   sola vez; un segundo ingreso a esa URL ya no la muestra.
2. Desde la ficha de una empresa → "Ver historial completo" → deben
   aparecer todas las suscripciones que haya tenido esa empresa, con la
   más reciente marcada "Vigente".
3. Crear una empresa eligiendo un plan sin módulos configurados (o sin
   elegir plan): debe aparecer la alerta y no debe crearse nada hasta
   marcar la casilla de confirmación. Igual al cambiar de plan de una
   empresa que hoy no tiene módulos activos, hacia un plan también sin
   módulos.
4. Confirmar que un administrador de empresa (no Superadministrador)
   recibe `403` al intentar entrar a `/superadmin/empresas/<id>/suscripciones/`
   o a resetear una contraseña por URL directa.

## Siguiente paso

Con la Fase C cerrada, según tu plan la Fase D es el middleware
`request.empresa` (reemplaza los `tenant_utils.py` temporales de cada
app) — o, si prefieres, definir primero el alcance exacto de los roles
`gerente`/`inventario`/`contador` que quedó abierto desde la Fase B.

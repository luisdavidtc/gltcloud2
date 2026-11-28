# GLT ERP Cloud — Plan técnico maestro

**Estado: plan sometido a tu validación. No se modificó ningún archivo
todavía** (tal como pediste: "antes de modificar cualquier archivo,
analiza toda la arquitectura existente y elabora un plan técnico
detallado").

## 0. Punto de partida (lo que ya existe y se va a reutilizar)

No se parte de cero. Ya está construido y validado por ti:

| Ya existe | Dónde | Se reutiliza para |
|---|---|---|
| `tenants.Empresa` (nombre comercial, razón social, NIT, dirección, ciudad, departamento, país, teléfono, WhatsApp, email, logo, moneda, zona horaria, **estado**, fecha de creación) | `tenants/models.py` | Es exactamente el modelo de "Administración de empresas" pedido — **no se crea de nuevo** |
| `tenants.Plan` (código, nombre, precio, máx. usuarios, máx. facturas/mes, duración de prueba) | `tenants/models.py` | Base de "Planes"; se le agrega el catálogo de módulos (ver Fase A) |
| `tenants.Suscripcion` (empresa, plan, estado: prueba/activa/vencida/cancelada, fecha inicio, fecha fin) | `tenants/models.py` | Es exactamente el concepto de "Licencias" que pide el documento (mismos 4 estados). **No se crea un modelo `Licencia` aparte** — sería duplicar lo mismo con otro nombre. Se le agrega la lógica de bloqueo de acceso (Fase D). |
| `Product.empresa`, `Category.empresa`, `Client.empresa`, `Proveedor.empresa` (obligatorios, con `unique_together` por empresa) | Entregas 1-2 | Ya cumplen "ningún usuario podrá acceder a datos de otra empresa" para esos 4 modelos |
| `inventory/clients/providers` filtran por empresa y devuelven 404 (no error de permiso) ante acceso cruzado por URL | Entregas 1-2 | Ya cumple "impedir cambiar empresa mediante la URL" para esos 3 módulos |
| `AuditedHistoricalRecords` (django-simple-history con IP) en `Proveedor` | `core/history.py` | Patrón reutilizable para auditoría (Fase C) |
| `CustomUser.es_admin` ya distingue `role == ADMIN` de `is_superuser` | `accounts/models.py` | Base para separar Superadministrador (plataforma) de Administrador (por empresa) — ver Fase B |
| `inventory/tenant_utils.py`, `clients/tenant_utils.py`, `providers/tenant_utils.py` (resuelven "la empresa actual" de forma temporal, sin middleware) | Entregas 1-2 | Se reemplazan por el middleware en la Fase D, sin tocar el resto de esas apps otra vez |

Pendiente del plan original (`tenants/ROADMAP.md`): Entregas 3-10
(Inventario/Compras, Ventas/Facturación, Caja/Gastos, Reparaciones,
Reportes/Dashboard, Middleware, Registro público). **Este documento las
absorbe y las reordena** dentro de las fases de abajo, porque varias de
las cosas nuevas que pides (roles ampliados, licencias que bloquean
acceso, caja obligatoria) dependen de que el middleware exista primero
— así que el orden cambia un poco respecto al roadmap original.

---

## 1. Decisiones de arquitectura (para tu validación explícita)

Estas son las decisiones de diseño más importantes; prefiero que las
apruebes antes de que se vuelvan código, porque son caras de revertir
después.

### 1.1 — Superadministrador = `is_superuser`, no un modelo nuevo
Django ya trae un campo `is_superuser` en el modelo de usuario (y
`CustomUser` hereda de `AbstractUser`, así que ya lo tiene). En vez de
crear un tipo de cuenta paralelo, el Superadministrador es un
`CustomUser` con `is_superuser=True` **y `empresa=None`** (la única
excepción permitida a "todo usuario debe tener empresa asignada" — se
valida explícitamente en el modelo, no se deja como un `NULL` accidental).
El panel `/superadmin/` se protege con un decorador que exige
`is_superuser=True`, separado por completo de los roles por-empresa
(`admin`, `gerente`, etc., ver 1.3).

### 1.2 — Licencia = `Suscripcion` (ya existe), con el bloqueo de acceso agregado
No se crea un modelo `Licencia`. Se extiende `Suscripcion` (o se usa tal
cual, según lo que falte) para que el middleware (Fase D) consulte la
suscripción activa de la empresa y bloquee el login si está vencida —
"impedirá iniciar sesión (o limitará el acceso)" se resuelve así: **si
la licencia está vencida, el login funciona pero cualquier vista de
datos redirige a una pantalla de "Licencia vencida, contacta a tu
administrador"**, en vez de bloquear el login en sí (mejor UX: el
usuario puede ver por qué no tiene acceso en vez de un error de
credenciales que no explica nada). Confirmar si prefieres bloquear el
login directamente en su lugar.

### 1.3 — Roles: se amplía el `TextChoices` existente, no se reemplaza
`CustomUser.Roles` pasa de 3 a 9 valores (se agregan `gerente`,
`compras`, `cajero`, `inventario`, `contador`, y el propio
`superadministrador` quizás ni siquiera necesita ser un "rol" per se,
ya que se distingue por `is_superuser`, no por `role` — el campo `role`
queda reservado a roles *dentro* de una empresa). Es un cambio aditivo
y seguro: los usuarios existentes (`admin`, `vendedor`, `tecnico`) no
se tocan, sus datos y permisos actuales no cambian. Sobre esos roles se
crean `Group` de Django con los permisos (`django.contrib.auth.models.Permission`)
correspondientes — así se cumple "usando el sistema de permisos de
Django" en vez de inventar uno nuevo.

### 1.4 — Módulos: catálogo + activación por empresa (no solo por plan)
`Modulo` (catálogo: código, nombre, ícono) + tabla intermedia
`EmpresaModulo` (empresa, módulo, activo, fecha de activación). Cada
`Plan` define qué módulos trae **por defecto** al contratarlo, pero el
Superadministrador puede activar/desactivar módulos por empresa de
forma individual (tal como pide el documento — "solo el
Superadministrador podrá activarlos"), sin depender de que cambie de
plan. Un middleware/decorador (`requiere_modulo('inventario')`) protege
cada app: si el módulo no está activo para la empresa, la sección
queda oculta del menú y sus URLs devuelven 403.

### 1.5 — Histórico: se agrega `estado`, nunca se hace `.delete()` físico
Los modelos críticos (`Sale`, futura `Compra`, `Client`, `Proveedor`,
movimientos de caja) pasan a tener un campo `estado` con al menos
`activo`/`anulado` (algunos ya tienen sus propios estados de workflow,
ej. `Sale.Estado` ya tiene `ANULADA`). **Las vistas de "eliminar" que
hoy hacen `.delete()` físico** (`client_delete`, `provider_delete`,
`category_delete`, `product_delete`, todas construidas en las Entregas
1-2) **cambian a marcar el estado en vez de borrar la fila** — esto es
un cambio de comportamiento real, no cosmético, así que es su propia
fase (Fase G) con su propia migración de datos y su propia validación,
no se cuela dentro de otra.

### 1.6 — Auditoría: dos mecanismos, no uno
- **`AuditedHistoricalRecords`** (ya usado en `Proveedor`) para los
  modelos donde ya existe o donde vale la pena una tabla espejo
  completa con cada versión histórica.
- **`RegistroAuditoria`** (nuevo, genérico y liviano: usuario, empresa,
  acción, modelo, id del objeto, valor anterior, valor nuevo, fecha)
  para eventos puntuales que no justifican una tabla espejo por modelo
  (ej. "el Superadministrador desactivó el módulo Compras de la
  empresa X", "se abrió sesión de soporte técnico"). Evita forzar
  `simple_history` en todos los modelos del sistema solo para cumplir
  "nunca eliminar el historial".

### 1.7 — Caja obligatoria: se implementa DESPUÉS de que caja sea multiempresa
El documento pide bloquear ventas si no hay caja abierta *ese día*.
Eso solo tiene sentido una vez que `cashregister` esté aislado por
empresa (si se implementa antes, "la caja del día" podría estar mal
calculada mezclando sesiones de distintas empresas). Por eso esta
regla de negocio queda en su propia fase, después de la Entrega 5
original (Caja/Gastos multiempresa).

---

## 2. Fases (orden final, con las dependencias resueltas)

Cada fase es una entrega independiente, funcional y verificable antes
de la siguiente — mismo estándar que las Entregas 1 y 2 ya aprobadas
(migraciones seguras de 3 pasos donde aplique, documentación
`tenants/ENTREGA_N.md`, sin tocar más de lo necesario).

| Fase | Contenido | Apps que toca | Depende de |
|---|---|---|---|
| **A** | Modelos nuevos y aditivos: `Modulo`, `EmpresaModulo`, `ConsentimientoAceptado`, `AccesoSoporte`, `RegistroAuditoria`. Solo tablas nuevas, cero riesgo. | `tenants` (nuevo submódulo o app `platform_admin`) | Nada — se puede hacer ya |
| **B** | Roles ampliados (`CustomUser.Roles` + `Group`s + permisos Django) | `accounts` | — |
| **C** | Panel `/superadmin/`: CRUD de empresas (crear con transacción: empresa + admin en un solo formulario), suspender/reactivar/eliminar (soft), licencias, activar módulos, cambiar plan, ver usuarios, ver auditorías, dashboard con estadísticas | app nueva `platform_admin` | A, B |
| **D** | Middleware multiempresa (`request.empresa`) + `CustomUser.empresa` (nullable solo para superadmin) + gate de licencia vencida + gate de módulo no activo. Reemplaza los `tenant_utils.py` temporales de `inventory`/`clients`/`providers` por `request.empresa` (una línea cada uno). | `accounts`, `tenants`, + 1 línea en `inventory`/`clients`/`providers` | A, B, C |
| **E** | Terminar el aislamiento multiempresa en las apps que faltaban del plan original: Inventario/Compras (Entrega 3), Ventas/Facturación con consecutivos por empresa (Entrega 4), Caja/Gastos (Entrega 5), Reparaciones (Entrega 6), Reportes/Dashboard/KPIs (Entrega 7) | `inventory`, `sales`, `cashregister`, `repairs`, `reports`, `dashboard` | D |
| **F** | Política de caja obligatoria (bloquear ventas sin caja abierta del día, por empresa) | `sales`, `cashregister` | E |
| **G** | Histórico real: `estado` en vez de `.delete()` físico en los modelos críticos | `clients`, `providers`, `inventory`, `sales`, `cashregister` | E |
| **H** | Seguridad: auditoría de que ninguna vista permite cambiar de empresa por URL (extender el patrón ya usado a las apps que faltaban), + conectar `RegistroAuditoria` en los puntos clave | Todas | E, G |
| **I** | Privacidad: pantalla de aceptación de términos/tratamiento de datos/contrato SaaS al crear empresa, con evidencia (fecha, hora, usuario, IP) | `platform_admin` o `tenants` | C |
| **J** | Soporte técnico: flujo de acceso con motivo/duración registrados, visible para el cliente | `platform_admin` | C, H |
| **K** | Registro público de empresas (autoservicio) — **pendiente de confirmar si todavía se quiere**, ver pregunta abierta 3.3 | `tenants` | D |

---

## 3. Preguntas abiertas (necesito tu respuesta antes de programar)

1. **Licencia vencida**: ¿bloquear el login por completo, o dejar entrar
   y mostrar una pantalla de "Licencia vencida" sin acceso a datos
   (recomendación de la sección 1.2)?
2. **Eliminar empresa**: el documento pide "Eliminar empresas cuando
   sea posible". Dado el punto 1.5 (nunca borrar histórico), la
   implementación real sería **suspender/cancelar** (estado), nunca un
   `DELETE` físico de una empresa con datos — ¿de acuerdo, o hay un caso
   de uso real para borrado físico (ej. una empresa de prueba vacía)?
3. **Registro público de empresas** (Fase K, Entrega 9 del plan
   original): este documento nuevo describe la creación de empresas
   **por el Superadministrador** (formulario único empresa+admin). ¿Sigue
   existiendo además un self-service donde cualquiera se registra solo,
   o el Superadministrador pasa a ser el único que crea empresas?
4. **Orden de arranque**: ¿empezamos por la Fase A (modelos nuevos,
   riesgo cero) o prefieres saltar directo a completar el aislamiento
   multiempresa que falta (Fase E, continuar con Inventario/Compras
   como Entrega 3 del plan original) y dejar Superadmin/Licencias/Auditoría
   para después? Ambos caminos son válidos; A es más rápido de entregar
   y validar, E es la base más urgente si ya hay empresas operando datos
   reales hoy.

---

## 4. Qué NO cambia (para tranquilidad)

- Ninguna URL, plantilla ni flujo de las Entregas 1-2 (Inventario,
  Clientes, Proveedores) se toca en la Fase A/B/C — son aditivas.
- El middleware (Fase D) es el único punto donde `inventory`/`clients`/`providers`
  se tocan de nuevo, y es un cambio de una línea por app (reemplazar la
  implementación interna de `obtener_empresa_actual`, no su firma ni
  quién la llama).
- Nada de esto requiere reescribir el proyecto ni cambiar el patrón de
  apps por dominio que ya tiene el ERP.

Quedo esperando tu validación del plan (y las respuestas a la sección 3)
antes de escribir el primer archivo.

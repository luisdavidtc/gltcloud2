# Fase A — Modelos nuevos (GLT ERP Cloud)

**Estado: entregada, pendiente de tu validación antes de la Fase B.**

## Nota sobre las preguntas abiertas del plan

Dijiste "continúa" sin responder las 4 preguntas de
`tenants/PLAN_GLT_ERP_CLOUD.md` §3, así que se procedió con las
opciones que ese documento recomendaba por defecto:
1. Licencia vencida → se implementará dejando entrar y mostrando una
   pantalla de "Licencia vencida" (no bloqueo de login) — **esto se
   construye en la Fase D, no en esta.**
2. Eliminar empresa → solo soft-delete (estado), nunca `DELETE` físico.
3. Registro de empresas → por ahora se asume que el Superadministrador
   es quien las crea (Fase C); el registro público (Fase K) queda en
   pausa hasta que confirmes si todavía se necesita.
4. Orden de arranque → se empezó por la Fase A (menor riesgo).

Si alguna de estas no es la decisión correcta, se puede ajustar antes
de que las fases siguientes dependan de ella (D y C son las primeras
en apoyarse en las decisiones 1 y 3).

## Qué se agregó

Nueva app **`platform_admin`** (separada de `tenants` a propósito:
`tenants` modela *qué es* una empresa/plan/suscripción; `platform_admin`
modela *cómo la administra* el Superadministrador):

- `Modulo` — catálogo global de módulos (Inventario, Compras, Ventas,
  Caja, Clientes, Proveedores, CRM, Contabilidad, Restaurante, Mobile,
  Retail, Food, Producción, Nómina, API, Reportes).
- `EmpresaModulo` — qué módulos tiene activos cada empresa, quién lo
  activó y cuándo. Único por (empresa, módulo).
- `ConsentimientoAceptado` — evidencia de aceptación de Términos,
  Política de tratamiento de datos o Contrato SaaS (fecha, hora,
  usuario, IP). Nunca se actualiza una fila existente: cada aceptación
  es un registro nuevo, para no perder el historial si el documento
  cambia de versión.
- `AccesoSoporte` — motivo, inicio y fin de cada vez que soporte técnico
  (incluido el Superadministrador) entra a ver datos de una empresa.
- `RegistroAuditoria` — bitácora genérica (usuario, empresa, acción,
  modelo, id, valor anterior/nuevo, fecha). Su `ModelAdmin` tiene
  `has_change_permission` en `False`: se puede consultar pero nunca
  editar, ni siquiera desde `/admin/`.

En `tenants/models.py`: se agregó `Plan.modulos` (ManyToMany hacia
`Modulo`) — qué módulos trae cada plan por defecto. No se creó un
modelo `Licencia` nuevo: como quedó dicho en el plan, `tenants.Suscripcion`
ya cumple ese rol (mismos 4 estados que pedía el documento: prueba,
activa, vencida/suspendida, cancelada).

## Migraciones

| Migración | Qué hace |
|---|---|
| `platform_admin/migrations/0001_initial.py` | Crea las 5 tablas nuevas. 100% aditiva. |
| `tenants/migrations/0002_plan_modulos.py` | Agrega `Plan.modulos` (M2M). No requiere backfill: un M2M nuevo empieza vacío para los planes que ya existan, no rompe ninguno. |

Dependencia cruzada entre apps, sin ciclos: `tenants.0001` →
`platform_admin.0001` (necesita que `Empresa` ya exista para las FK) →
`tenants.0002` (necesita que `Modulo` ya exista para el M2M).

## Comando de siembra

`python manage.py seed_modulos` — crea/actualiza los 16 módulos del
catálogo (idempotente, mismo patrón que `seed_planes` de la Fase 1). No
activa ningún módulo para ninguna empresa — eso es una decisión del
Superadministrador, que se construye en la Fase C.

## Riesgos

Ninguno: es una app completamente nueva, sin vistas, sin URLs, sin
tocar ningún archivo de `sales`, `inventory`, `clients`, `providers`,
`cashregister`, `repairs`, `reports`, `dashboard` ni `accounts`. La
única modificación a una app existente es el campo M2M nuevo en
`tenants.Plan`, que no afecta ninguna consulta ni vista actual (nada en
el código de hoy usa `Plan.modulos` todavía).

## Cómo validar

1. `python manage.py migrate`.
2. `python manage.py seed_modulos` — debe imprimir 16 líneas "creado".
3. `/admin/platform_admin/modulo/` — deben verse los 16 módulos.
4. `/admin/tenants/plan/` — al editar un plan, debe aparecer un selector
   múltiple "Módulos incluidos" (vacío por defecto, no rompe nada).
5. Confirmar que **todo el resto del sistema sigue funcionando exactamente
   igual** que antes (nada se tocó fuera de lo descrito arriba).

## Siguiente paso

Fase B (roles ampliados en `CustomUser` + grupos/permisos de Django),
o ajustar las decisiones de la sección "Nota" de arriba si alguna no es
la que querías antes de seguir.

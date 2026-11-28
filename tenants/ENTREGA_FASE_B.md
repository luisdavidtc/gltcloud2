# Fase B — Roles ampliados (GLT ERP Cloud)

**Estado: entregada, pendiente de tu validación antes de la Fase C.**

## Qué se agregó

### `accounts/models.py`
`CustomUser.Roles` pasó de 3 a 8 valores: se agregaron `gerente`,
`compras`, `cajero`, `inventario`, `contador`. Los 3 que ya existían
(`admin`, `vendedor`, `tecnico`) no cambiaron de valor ni de
comportamiento — cambio 100% aditivo.

### `accounts/migrations/0002_alter_customuser_role.py`
Solo cambia los `choices` del campo `role` (metadato, no la columna en
sí, que ya era `varchar`). No requiere backfill: ningún usuario existente
pierde ni cambia su rol actual.

### `accounts/management/commands/seed_roles_groups.py`
Comando idempotente (`python manage.py seed_roles_groups`) que:
1. Crea/actualiza un `Group` de Django por cada uno de los 8 roles
   ("Rol: Administrador", "Rol: Gerente", etc.), con un conjunto de
   permisos base por modelo (ver el mapeo `PERMISOS_POR_ROL` en el
   propio comando — es un punto de partida razonable, ajustable después
   a mano desde `/admin/auth/group/`).
2. Sincroniza la membresía de cada usuario existente a su Group
   correspondiente según su campo `role` (no toca `is_staff`/`is_superuser`).

**Importante — qué NO cambia esto:** los `Group`/`Permission` quedan
poblados y listos para el admin de Django (si algún usuario llega a
tener `is_staff=True`, el framework de permisos de Django ya gobierna
ahí automáticamente qué puede ver/editar). **No se tocó el mecanismo de
autorización real del ERP** (`accounts.decorators.role_required`, que
compara `request.user.role` contra una lista de roles permitidos por
vista) — sigue siendo la autoridad dentro del ERP, sin cambios. Cambiar
las ~30 vistas del sistema para que usen `has_perm()` de Django en vez
de `role_required` sería una migración de autorización completa, de
alto riesgo, y no es lo que pediste para esta fase.

### Dos roles conectados a vistas existentes (para que sean funcionales)
- `cashregister/views.py::ROLES_CAJA`: se agregó `'cajero'` (antes solo
  `admin`/`vendedor`).
- `providers/views.py::ROLES_COMPRAS`: se agregó `'compras'` (antes
  solo `admin`/`vendedor`).

Son **ampliaciones** de acceso, no restricciones: ningún usuario que ya
podía entrar a Caja o Proveedores pierde acceso. `gerente`, `inventario`
y `contador` quedan con su `Group`/permisos de Django creados, pero
deliberadamente **no** se conectaron todavía a ningún `role_required`
de una vista específica: el plan no especifica con precisión suficiente
qué debería ver cada uno (ej. ¿debería "gerente" ver los Reportes,
hoy exclusivos de `admin`? ¿"contador" debería poder anular ventas?) y
decidir eso unilateralmente sería alterar el control de acceso actual
sin tu confirmación explícita. Queda como pregunta abierta para la
Fase C o para cuando definas el alcance exacto de cada rol.

## Riesgos

Ninguno de ruptura: los 3 roles originales no cambiaron, ningún usuario
existente cambia de acceso salvo ganar entrada a Caja/Proveedores si su
rol ya era compatible (imposible hoy, porque nadie tiene todavía rol
`cajero`/`compras` asignado — son roles nuevos, cero usuarios los usan
hasta que se les asigne a propósito).

## Cómo validar

1. `python manage.py migrate` (aplica la migración 0002 de `accounts`,
   metadatos únicamente).
2. `python manage.py seed_roles_groups` — debe crear/actualizar 8 Groups.
3. `/admin/accounts/customuser/` — al crear o editar un usuario, el
   selector de "Rol" debe mostrar las 8 opciones.
4. `/admin/auth/group/` — deben verse los 8 Groups con sus permisos.
5. Confirmar que los usuarios `admin`/`vendedor`/`tecnico` que ya
   existían siguen entrando exactamente a las mismas pantallas que
   antes (nada cambió para ellos).

## Siguiente paso

Fase C (panel `/superadmin/`: CRUD de empresas con transacción
empresa+admin, licencias, activar módulos, cambiar plan, ver usuarios,
ver auditorías, dashboard) — o definir primero el alcance exacto de
`gerente`/`inventario`/`contador` si prefieres cerrar eso antes de
seguir.

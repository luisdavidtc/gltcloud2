# SaaS Multiempresa — Hoja de ruta (Fases 2-7)

**Estado actual: Fase B (roles ampliados) completada, pendiente de tu
validación antes de la Fase C (panel Superadministrador).** Ver
`tenants/ENTREGA_1.md`, `tenants/ENTREGA_2.md`,
`tenants/AUDITORIA_FASE1_CIERRE.md`, `tenants/ENTREGA_FASE_A.md` y
`tenants/ENTREGA_FASE_B.md` para el detalle completo de cada entrega.
Este documento es el plan general para lo que sigue.

## Reglas permanentes (vigentes desde la Entrega 2 en adelante)

Aplican a **todas** las entregas futuras, no solo a la que las originó:

1. **Nunca perder datos de ninguna empresa durante una actualización.**
   Toda migración de datos de este proyecto es aditiva (asigna, nunca
   borra) y su reversión es deliberadamente conservadora.
2. **Toda migración debe preservar la información existente.** El patrón
   estándar de 3 pasos (nullable → backfill → obligatorio) es la forma en
   que se garantiza esto para cada `empresa_id` nuevo; no se usa ningún
   atajo de un solo paso sobre tablas con datos reales.
3. **Toda función nueva debe ser compatible con empresas ya registradas.**
   Cada migración de backfill reutiliza la Empresa existente en vez de
   crear una nueva; ninguna entrega reinterpreta datos ya asignados por
   una entrega anterior.
4. **Respaldo antes de cualquier migración importante.** Cada
   `ENTREGA_N.md` incluye el respaldo como primer paso explícito de la
   validación. No puedo ejecutar el respaldo por ti en este entorno (sin
   acceso a tu base de datos real) — es el primer paso manual que te
   corresponde antes de correr `migrate` en tu entorno.
5. **La arquitectura debe quedar lista para superadmin, planes, pagos,
   auditoría y backups sin rehacer el sistema.** Ya cubierto desde la
   Fase 1: `Empresa.estado` + `Plan`/`Suscripcion` (planes y, más
   adelante, un panel de superadmin que liste/filtre por `Empresa`);
   `AuditedHistoricalRecords` (ya usado en `Proveedor`) como patrón
   reutilizable de auditoría para los modelos que se vayan agregando; y
   ninguna migración asume una herramienta de backup específica (son
   migraciones Django estándar, restaurables con cualquier respaldo de
   PostgreSQL/SQLite).

## Por qué me detuve después de la Fase 1

Las reglas que diste son exactamente las que un arquitecto senior aplicaría
aquí, y por eso las sigo al pie de la letra:

- *"NO romper ninguna funcionalidad existente"* + *"cada cambio debe poder
  probarse antes de continuar"*: agregar `empresa_id` a 19 modelos que ya
  tienen filas en producción, y luego reescribir cada consulta (~27 puntos
  identificados) para filtrar por empresa, es un cambio de una sola vez
  sobre datos reales. Si algo queda mal filtrado, el resultado es el peor
  posible en un SaaS: una empresa viendo datos de otra. Eso no se hace en un
  solo salto sin poder correr la migración y las pruebas contra una base de
  datos real primero.
- No tengo acceso a un entorno con Django/PostgreSQL corriendo en esta
  sesión (sin red para instalar dependencias), así que no puedo ejecutar
  `makemigrations`/`migrate`/tests contra datos reales para verificar la
  Fase 2 antes de entregarla. Entregar 6 fases más "a ciegas" sobre datos
  de producción sería justamente romper la regla más importante que pediste.
- Tu propia Fase 8 pide "esperar validación antes de continuar".

Lo que sí entregué (Fase 1) es 100% seguro de aplicar: son tablas nuevas
(`tenants_empresa`, `tenants_plan`, `tenants_suscripcion`), no tocan ninguna
tabla existente, y se puede probar de forma aislada (crear una Empresa desde
`/admin/`, correr `seed_planes`) sin ningún riesgo para lo que ya funciona.

## Cómo se haría cada fase siguiente (para tu validación)

### Fase 2 — Relacionar Empresa con los 19 modelos existentes
Estrategia segura (la estándar para retrofit de multi-tenancy sobre datos
vivos), por app, una migración a la vez:
1. Agregar el campo **nullable** `empresa = models.ForeignKey(Empresa, null=True, blank=True, ...)`
   a cada modelo (nunca `null=False` en el mismo paso: rompería el
   `migrate` porque las filas existentes no tienen valor).
2. Migración de datos (`RunPython`) que crea una `Empresa` "Mi Empresa"
   (usando los datos que ya existen en `company.models.Company`, si existe)
   y asigna esa empresa a **todas** las filas existentes de cada tabla.
3. Migración separada que cambia el campo a `null=False` una vez que se
   confirmó que el paso 2 dejó cero filas sin empresa (`WHERE empresa_id
   IS NULL`).
4. Recién ahí se agregan los `Meta.indexes`/`unique_together` que necesiten
   incluir `empresa` (ej. `numero_factura` único *por empresa*, no global).

Se haría app por app (`clients` primero, por ser la más simple y sin
dependencias, hasta `sales`/`cashregister`, las más críticas, al final),
verificando después de cada una que el módulo sigue funcionando antes de
seguir con la siguiente — nunca las 8 apps en una sola migración.

### Fase 3 — Filtrado automático por empresa
- Un `ModelManager` propio (`EmpresaQuerySetMixin`) en `core/` que todas las
  apps reutilicen, con un método `.para(request)` o `.del_tenant(empresa)`,
  para no repetir `.filter(empresa=...)` a mano en cada vista y no olvidarlo
  en ninguna (el riesgo real de fuga de datos entre empresas está en la
  vista que alguien olvide filtrar).
- Alternativa más segura todavía: un manager por defecto que **siempre**
  filtra por la empresa activa en el `request` actual (vía `threading.local`
  poblado por el middleware de la Fase 6), de forma que sea imposible
  hacer una consulta sin el filtro por accidente. Se evaluaría cuál de las
  dos encaja mejor sin reescribir toda la capa de vistas de una vez.

### Fase 4 — Registro de empresa (self-service signup)
Vista nueva y aislada (`tenants/views.py::registro`), en una transacción
atómica que crea, en orden: `Empresa` → `CustomUser` administrador → su
`company.models.Company`/`PrintSettings`/`InvoiceSettings` inicial → la
`CashSession`/caja principal → la numeración inicial de facturación. Si
cualquier paso falla, se revierte todo (nada de empresas "a medias").

### Fase 5 — Planes (ya preparado en esta entrega)
`Plan`/`Suscripcion` ya existen (Fase 1). Falta: al registrar una empresa
(Fase 4), crearle automáticamente una `Suscripcion` al plan "Prueba
gratuita"; y un `Empresa.esta_activa` ya deja el gancho para que el
middleware (Fase 6) bloquee el acceso si la prueba/plan venció. Sin cobros
todavía, como pediste.

### Fase 6 — Middleware
`tenants/middleware.py::EmpresaMiddleware`, después de
`AuthenticationMiddleware` en `MIDDLEWARE`: si `request.user` está
autenticado, hace `request.empresa = request.user.empresa` (requiere que la
Fase 2 le haya agregado `empresa` a `CustomUser`) y lo deja disponible para
todas las vistas y para el manager de la Fase 3.

### Fase 7 — No tocar la interfaz
Todo lo anterior es intencionalmente invisible para el usuario final: mismas
plantillas, misma navegación. Los únicos cambios de UI serían el formulario
de registro nuevo (Fase 4, página nueva, no reemplaza nada existente) y,
opcionalmente, mostrar el nombre de la empresa activa en la barra superior
(cosmético, se validaría contigo antes de tocar `base.html`).

## Qué necesito de ti para arrancar la Fase 2

1. Confirmar el orden de apps sugerido (`clients` → `providers` →
   `inventory` → `repairs` → `cashregister` → `sales` → `company` /
   `accounts` al final, por ser las más sensibles).
2. Confirmar que puedo crear la "Empresa" inicial usando los datos que ya
   existan en `company.models.Company` (si hay una tienda ya configurada),
   para que todos los datos actuales del ERP queden asignados a esa empresa
   automáticamente y nadie pierda acceso a su información el día del
   despliegue.
3. Sea en este entorno o el tuyo, correr `python manage.py migrate --plan`
   de cada migración de datos antes de aplicarla contra la base real.

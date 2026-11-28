# Multipaís (Colombia + Venezuela) — FASE 1: catálogo, `EmpresaPais` y config fiscal de Venezuela

## Por qué esta entrega es "Fase 1" y no las 28 secciones completas

Tu pedido es, en la práctica, un proyecto grande: selector visual +
sesión + middleware + páginas de configuración fiscal por país +
integración con facturación y contabilidad + 10 escenarios de prueba.
Aplicé el mismo criterio que ya usamos juntos para el rediseño
multiempresa (que sigue en curso, con la Fase 1 entregada y las Fases
2-4 pendientes de tu validación): **construir la base real primero,
verificada a fondo, antes de conectarla a login/middleware/vistas** —
en vez de tocar 15 archivos a la vez sin poder probar cada pieza por
separado.

Elegí como "Fase 1" del multipaís exactamente la parte que **no
depende de nada pendiente de aprobación**: el catálogo de países y
monedas, la relación explícita Empresa+País, y la configuración fiscal
de Venezuela (que hoy no existe en ningún lado). El selector en el
login, `request.pais_actual`, el middleware y las páginas
`/configuracion/fiscal/...` si dependen de tocar `login_view` y
`EmpresaMiddleware` — los mismos archivos que la Fase 2 del rediseño
multiempresa, todavía sin tu validación — así que los dejo para
después de que definamos juntos cómo se combinan las dos cosas (un
usuario que cambia de empresa, ¿mantiene el país o cada empresa trae
el suyo? Es una pregunta que toca resolver junto con esa fase, no
antes).

Esta vez sí construí código real, no solo un documento (como me
pediste explícitamente en el punto 25): modelos, migraciones de
esquema y de datos, capa de servicios, y pruebas reales contra una
copia de tu base de datos.

---

## 1. Análisis previo (antes de escribir cualquier modelo)

Encontré algo importante que cambia el diseño para bien: **la
configuración fiscal de Colombia ya existe**, solo que no está
nombrada como tal.

- `company.Company` (+ sus sub-modelos `InvoiceSettings`, `SalesSettings`)
  ya es, en la práctica, la configuración fiscal colombiana por
  empresa: tiene NIT, régimen tributario, responsable de IVA, moneda,
  resolución DIAN, prefijo y consecutivo de facturación.
- `Sale.asignar_numero_factura()` (`sales/models.py`) **ya** consume
  `InvoiceSettings.consecutivo_actual` con `select_for_update()` para
  numerar cada venta — la "capa de configuración que determina cómo
  funciona el país" que pide el punto 11 de tu mensaje **ya existe
  para Colombia**, no hubo que crearla.
- `tenants.Empresa.pais` y `tenants.Empresa.moneda` son texto libre,
  sin ningún catálogo detrás — exactamente el "país solo visual" que
  quieres dejar de tener. No se tocaron en esta fase (se quedan
  funcionando igual que hoy, como snapshot heredado); en el estado
  real de tu base de datos, las 3 empresas existentes tienen
  `pais='Colombia'` y `moneda='COP'`.

Por esto, **no se creó un `ConfiguracionFiscalColombia` nuevo** (habría
sido exactamente la duplicación que tu punto 5 pide evitar): se
reutiliza `company.Company` tal cual está, sin tocarla ni una línea.

---

## 2. Archivos nuevos

App nueva: **`localization`**.

- `localization/apps.py`, `localization/__init__.py` — configuración
  de la app.
- `localization/models.py` — 4 modelos (detalle abajo).
- `localization/services.py` — la capa de localización centralizada
  (punto 18 de tu pedido: "cuando un if sea inevitable, centralízalo").
- `localization/migrations/0001_initial.py` — migración de esquema
  (100% aditiva: 4 tablas nuevas, ningún modelo existente tocado).
- `localization/migrations/0002_seed_monedas_paises.py` — migración de
  datos: catálogo de Colombia/Venezuela y COP/VES/USD.
- `localization/migrations/0003_backfill_empresapais_colombia.py` —
  migración de datos: `EmpresaPais(Colombia)` para cada empresa
  existente.

## 3. Archivos modificados

- `erp_config/settings.py` — se agregó `'localization'` a
  `INSTALLED_APPS`. Es el único archivo existente que se tocó en toda
  esta fase.

## 4. Modelos nuevos (los 4 de `localization`)

### `Moneda`
Catálogo formal (punto 7: "la moneda debe tener representación
formal"): `codigo` (ISO 4217, único), `nombre`, `simbolo`, `activa`.

### `Pais`
Catálogo de países soportados: `codigo` (ISO 3166-1 alfa-2, único),
`nombre`, `bandera_emoji`, `moneda_predeterminada` (FK a `Moneda`),
`identificador_fiscal_nombre` (texto: "NIT" para Colombia, "RIF" para
Venezuela — para no codificar esa palabra a mano en cada
formulario/factura), `activo`, `orden`.

### `EmpresaPais`
La relación explícita Empresa + País que pide tu punto 3: `empresa`
(FK a `tenants.Empresa`), `pais` (FK a `Pais`), `moneda_operativa` (FK
a `Moneda` — puede ser distinta a la predeterminada del país, para el
caso de Venezuela operando en USD que menciona tu punto 7),
`es_predeterminado`, `activo`, `fecha_asignacion`, `asignado_por`.

Dos `UniqueConstraint` a nivel de base de datos:
- Una empresa no puede tener el mismo país asignado dos veces.
- Una empresa no puede tener dos países marcados como "predeterminado"
  a la vez (mismo patrón que ya usamos en `UsuarioEmpresa.es_principal`
  de la Fase 1 del multiempresa — reconocerás el criterio).

Compatible con multisucursal (tu punto 14) sin necesitar código
adicional: como cada sucursal ya es su propia `Empresa` (Fase 1 del
rediseño multiempresa), puede tener su propia fila `EmpresaPais` —y
por lo tanto su propia configuración fiscal— distinta a la de su
empresa principal, heredado automáticamente por apoyarse en `Empresa`.

### `ConfiguracionFiscalVenezuela`
El detalle fiscal venezolano, en su propio modelo (nunca forzado
dentro de los campos colombianos de `Company`): `empresa_pais`
(OneToOne), `rif`, `razón social`, `nombre comercial`, `dirección`,
`estado_venezuela`, `municipio`, `régimen fiscal`, `responsable_iva`,
`iva_porcentaje` (configurable, no fijo en el código — la alícuota
venezolana cambia por decreto), `aplica_islr`, `providencia_fiscal`,
`prefijo_facturacion`, `consecutivo_inicial`/`consecutivo_actual`. No
afirma ni simula ninguna integración real con el SENIAT (tu punto 6):
son solo los campos donde guardar esos datos el día que se conecte un
proveedor fiscal autorizado.

## 5. Capa de servicios (`localization/services.py`)

El único archivo del proyecto que distingue por país — así se evita el
"if pais == 'CO': ... elif pais == 'VE': ..." repartido que pide
evitar tu punto 18:

- `pais_predeterminado_de(empresa)` — el país preseleccionado de una
  empresa (lo usará el login de la Fase 2).
- `paises_habilitados_de(empresa)` — los países activos de una empresa
  (para el selector, Fase 2).
- `configuracion_fiscal_de(empresa_pais)` — devuelve el objeto
  correcto (`company.Company` o `ConfiguracionFiscalVenezuela`) según
  el país, sin que quien llama necesite saber cuál es cuál.
- `configuracion_fiscal_completa(empresa_pais)` — centraliza la regla
  de "qué cuenta como configuración mínima completa" por país (tu
  punto 20: "Complete la configuración fiscal de [país]").

Agregar Ecuador/Perú/México más adelante significa, en esta capa,
sumar una entrada a los dos diccionarios `_RESOLUTORES_...` /
`_VALIDADORES_...` del final del archivo — no tocar cada vista de
`sales`, `accounting`, etc.

## 6. Migraciones ejecutadas y datos migrados (contra una copia de tu base de datos real)

1. `localization.0001_initial` — esquema, sin datos.
2. `localization.0002_seed_monedas_paises` — creó 3 `Moneda` (COP,
   VES, USD) y 2 `Pais` (Colombia 🇨🇴, Venezuela 🇻🇪).
3. `localization.0003_backfill_empresapais_colombia` — creó 3
   `EmpresaPais`, una por cada empresa existente en tu base de datos
   (Eagle Technology, Eagle Future, Master Store 3), todas con
   `pais=Colombia`, `moneda_operativa=COP`, `es_predeterminado=True`,
   `activo=True` — exactamente lo que ya tenían en el campo de texto
   libre `Empresa.pais`/`Empresa.moneda`, ahora como relación
   explícita.

Ninguna empresa quedó marcada con "configuración fiscal completa" a la
fuerza: se dejó que `localization.services.configuracion_fiscal_completa()`
lo determine leyendo el `Company` real de cada una — de las 3, solo
Eagle Technology ya tiene una fila `Company` con NIT, y aun así dio
`False` porque le falta `regimen_tributario` (un dato real, no
inventado: se verificó contra la fila real de tu base de datos). Esto
es exactamente el comportamiento que pide tu punto 20: nunca se
inventa un dato fiscal que falta.

## 7. Pruebas ejecutadas (contra una copia de `db.sqlite3`, restaurada intacta al terminar)

1. **Catálogo**: 3 `Moneda` y 2 `Pais` creados con los datos
   correctos, `Pais.moneda_predeterminada` resuelta correctamente
   (Colombia→COP, Venezuela→VES).
2. **Backfill**: las 3 empresas reales de tu base de datos obtuvieron
   su `EmpresaPais(Colombia)`, verificado uno por uno.
3. **Resolución de configuración fiscal de Colombia**: para las 3
   empresas, `configuracion_fiscal_de()` devolvió su `Company` real (o
   `None` si no la tenían creada todavía) — sin inventar nada;
   `configuracion_fiscal_completa()` reflejó fielmente el estado real
   de cada una (incluida Eagle Technology, con NIT pero sin régimen
   tributario → `False`, correcto).
4. **Multipaís real en una misma empresa**: se habilitó Venezuela para
   Eagle Technology (que ya operaba en Colombia) → sin
   `ConfiguracionFiscalVenezuela` todavía, `completa=False`; al
   crearla con RIF y razón social, pasó a `True` — **sin que la
   configuración de Colombia de esa misma empresa se alterara en
   absoluto** (mismo NIT antes y después).
5. **Aislamiento entre empresas**: Master Store 3 (que no habilitó
   Venezuela) no tiene ninguna fila `ConfiguracionFiscalVenezuela`
   propia ni ve la de Eagle Technology — confirmado explícitamente.
6. **Constraint "no duplicar empresa+país"**: se intentó asignar
   Venezuela dos veces a la misma empresa → rechazado por la base de
   datos.
7. **Constraint "un solo país predeterminado por empresa"**: se
   intentó marcar Venezuela como predeterminado mientras Colombia ya
   lo era para la misma empresa → rechazado por la base de datos, el
   valor no cambió.
8. **Regresión de Contabilidad y 2FA/TOTP**: `python manage.py check`
   limpio; `ModuloProtegido` (Contabilidad incluida) y
   `CustomUser.two_factor_enabled` siguen exactamente igual — nada de
   `security`/`accounting`/`accounts` se modificó en esta fase.
9. **Regresión general**: `makemigrations --check --dry-run` sin
   cambios pendientes; ninguna migración de ninguna otra app se generó
   ni se alteró.

**Todas las pruebas pasaron correctamente.**

## 8. Qué NO se hizo todavía (y por qué)

- **Selector de país en el login** (punto 1) y **`request.pais_actual`
  en sesión/middleware** (punto 2, 15, 21): requieren tocar
  `login_view`/`LoginForm` y `EmpresaMiddleware` — los mismos puntos
  de entrada de la Fase 2 del rediseño multiempresa, todavía sin tu
  validación. Se resuelven juntas para no reprogramar el login dos
  veces.
- **Páginas `/configuracion/fiscal/colombia/` y `/venezuela/`** (punto
  9): vistas y templates nuevos, dependen de que exista
  `request.pais_actual` primero.
- **Facturación/Contabilidad realmente "leyendo" el país activo**
  (puntos 11, 12): para Colombia el mecanismo ya existe
  (`InvoiceSettings.consecutivo_actual`, sin tocar); para que una
  venta en una empresa con Venezuela activa use
  `ConfiguracionFiscalVenezuela.consecutivo_actual` en vez de
  `Company`, `Sale.asignar_numero_factura()` necesita saber cuál es el
  país activo de la sesión — eso depende del middleware de arriba.
- **Panel del Superadministrador para asignar/activar países por
  empresa** (punto 16): vista nueva sobre `EmpresaPais`, se agrega
  junto con las páginas de configuración fiscal.
- Las pruebas 1-4 y 9-10 de tu punto 26 (login → dashboard → factura
  con moneda) no se pudieron ejecutar todavía de extremo a extremo
  porque dependen de la Fase 2 (login/middleware) — sí se probó, al
  nivel de modelos y servicios, el equivalente de las pruebas 3, 4, 5 y
  8 (cambio de país sin afectar al otro, aislamiento entre empresas,
  empresa existente antes de la migración sigue funcionando).

## 9. Pendiente de tu parte

- Correr `python manage.py migrate` en tu entorno local (aplica
  también las migraciones pendientes de las entregas anteriores:
  `accounts.0006`, `tenants.0004`/`0005`, `security.0005`, si no las
  habías aplicado ya).
- Confirmarme si avanzamos con la Fase 2 del multipaís (selector +
  sesión + middleware + páginas de configuración fiscal) ahora, o
  primero cerramos las Fases 2-4 del rediseño multiempresa que ya
  estaban en curso — las dos comparten los mismos archivos de entrada
  (`login_view`, `EmpresaMiddleware`) y conviene no tocarlos dos veces
  por separado.

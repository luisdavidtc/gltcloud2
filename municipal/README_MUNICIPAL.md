# GLT Cloud Municipal — Gestión Municipal (FASE 1: solo estructura)

**Estado: demostrativo.** 17 módulos / 118 submódulos con página propia, menú, KPIs, búsqueda,
filtros, tabla, formulario visual y área de reportes. **No hay lógica de negocio, modelos ni migraciones.**
Los datos son ficticios (`demo.py`) y todo botón de guardar/eliminar solo muestra
"Funcionalidad en desarrollo".

## Archivos
| Archivo | Función |
|---|---|
| `catalogo.py` | Único lugar donde se definen módulos, submódulos y columnas (Python puro). |
| `demo.py` / `dashboard_demo.py` | Generan filas, KPIs y formularios ficticios de forma determinista. |
| `views.py`, `urls.py` | 3 vistas genéricas: `/municipal/`, `/municipal/<modulo>/`, `/municipal/<modulo>/<seccion>/`. |
| `acceso.py` | Quién puede ver las pantallas (ver abajo). |
| `templates/municipal/`, `static/css/municipal.css`, `static/js/municipal.js` | Interfaz reutilizable (parciales de tabla, KPIs, modal, reportes). |

Cambios en archivos existentes: `settings.py` (app, context processor, 2 banderas), `urls.py` (2 rutas),
`templates/base.html` (CSS, include del menú, ocultar menú comercial en modo municipal),
`static/js/sidebar.js` (atributo opcional `data-exact`), `security/privilegios.py` (`municipal.ver`),
`seed_modulos.py` (módulo `gestion_municipal`), `tenants/middleware.py` (`/portal/` exento).

## Cómo verlo
1. En desarrollo (`DEBUG=True`) el menú **Gestión Municipal** aparece solo (bandera `MUNICIPAL_VISTA_PREVIA`),
   para usuarios con el privilegio `municipal.ver` (Dueño/administrador siempre; gerente y contador por defecto).
2. En producción: `MUNICIPAL_VISTA_PREVIA=False` (por defecto) y se activa por empresa con
   `python manage.py seed_modulos` + activar `gestion_municipal` desde el Superadministrador.

## Modo municipal (preparado, sin aislamiento real)
* **Interfaz (hecho):** si la empresa tiene `gestion_municipal` activo, `base.html` oculta Ventas/POS,
  Cotizaciones, Inventario y Tienda Online. No se borra ni se desactiva nada: las rutas y tablas siguen intactas.
* **Pendiente — backend/API:** hoy las rutas comerciales siguen accesibles por URL. Plan: decorador
  `@requiere_modo('comercial'|'municipal')` junto a `@requiere_modulo`, aplicado también a la futura API.
* **Pendiente — datos:** cada tabla municipal deberá llevar `empresa` FK y filtrarse por `request.empresa`
  (patrón de `tenants`). **Hoy NO existe aislamiento de datos municipales** porque no existen datos.
* Un campo `Empresa.tipo_organizacion` sería más limpio que usar un módulo como interruptor; se difirió
  para no crear migraciones en esta fase.

## Siguiente fase (por submódulo)
Modelos + migraciones con `empresa`, vista propia declarada antes de la ruta genérica, permisos por módulo,
marcar `real=True` en el catálogo, tests. Orden sugerido: Configuración institucional → Tributos/Catastro →
Presupuesto → Tesorería → Contabilidad gubernamental → resto.

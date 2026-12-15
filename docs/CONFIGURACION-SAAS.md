# Configuración SaaS · avance de implementación

Base: `3cdc615`, versión publicada del asistente de configuración inicial. El rediseño visual anterior del asistente es un trabajo independiente y no forma parte de este avance.

## Fase 0 · Auditoría

- El tenant de las vistas autenticadas se obtiene en `EmpresaMiddleware`. Los accesos adicionales se resuelven mediante `EmpresaAcceso` y las sucursales son empresas con una matriz relacionada.
- `EmpresaModulo` y `requiere_modulo()` ya resuelven derechos efectivos de módulos. Los roles se gestionan en `security/privilegios.py`. El soporte existente registra el motivo de entrada, pero su acceso al ERP es amplio.
- `Plan` y `Suscripcion` existen. Los cambios de plan crean períodos históricos, pero antes el nombre, el precio y los límites seguían dependiendo de un catálogo editable. No existía un libro de cobros de suscripciones.
- Wompi está integrado al checkout de Tienda. La validación de eventos y transacciones de ese módulo no configura por sí misma un comercio de cobro para GLT Cloud.
- Los cinco enlaces iniciales llevaban a pantallas pendientes. No se identificó un servicio de copias autenticado y utilizable en esta instancia. El entorno de desarrollo no tiene `pg_dump` instalado para ensayar una restauración PostgreSQL.
- La suite inicial con SQLite ligera encontró 38 casos y 2 fallos preexistentes en `tenants.tests`: respuesta esperada al intentar abrir un cliente de otra empresa y visibilidad del selector con una sola empresa.

## Fases 1 y 2 · Acceso y licencia

La ficha del superadministrador permite emitir, activar, renovar, suspender o revocar una licencia. La empresa consulta la ficha y su auditoría. El derecho se calcula en el backend desde vigencia y gracia. El modo de solo lectura de las licencias nuevas permite una lista explícita de consultas, exportaciones, seguridad y trámites del plan. La tienda pública usa la misma situación de licencia al admitir un pedido nuevo. Las empresas con suscripciones anteriores conservan su política anterior hasta que se emite una licencia SaaS. Las licencias perpetuas no tienen vencimiento.

La alerta de gracia o vencimiento próximo aparece en el ERP. La entrega no incluye notificaciones automáticas fuera de la aplicación ni renovación programada. Queda por revisar la totalidad de las rutas históricas, trabajos en segundo plano y accesos de soporte antes de ampliar de forma general la lista de consultas autorizadas.

## Fase 3 · Contrato, solicitudes y pagos

- En nuevas suscripciones, el guardado congela el nombre, el precio mensual y los límites disponibles del plan. El historial anterior se muestra sin atribuir precios retroactivos.
- El plan muestra módulos asignados, usuarios activos propios y sucursales registradas. En empresas con licencia SaaS, el alta o reactivación de usuarios propios desde Cuentas valida el límite dentro de una transacción con bloqueo de la fila de empresa.
- Las empresas registran solicitudes comerciales y consultan respuestas. El superadministrador responde desde la ficha de la empresa y la transición se audita.
- Los pagos manuales reúnen referencia, método, importe en COP y un comprobante cifrado de hasta 2 MB. Existe un registro por combinación de empresa, medio y referencia normalizada. El personal autorizado contrasta el pago y registra su decisión con una nota de conciliación. La aprobación no renueva la licencia automáticamente.
- Pendientes: editor comercial ampliado, publicación de versiones de planes, facturación periódica, ingresos recurrentes, cuotas de documentos y almacenamiento, y pasarela automática de suscripciones. Los pagos de la tienda son ajenos a este flujo.

## Fase 4 · API de catálogo

El endpoint GET consulta productos del local de la credencial, con existencias opcionales, paginación por cursor y cuota diaria UTC compartida por empresa. Requiere licencia operativa, suscripción vigente, cuota superior a cero y módulo de inventario efectivo. La clave se muestra una vez. Se guarda una huella SHA-256 de una clave aleatoria de alta entropía. El panel permite emitir y revocar claves, revisar el último uso y consultar consumo. El servicio aplica vencimiento y deshabilitación por entorno.

Pendientes: OAuth 2.0, rotación coordinada, filtro IP, límites de tráfico no autenticado a nivel de gateway, escritura mediante servicios de dominio, otros recursos, Swagger interactivo y webhooks. El contador publicado mide solicitudes de catálogo admitidas.

## Fase 5 · Exportaciones y respaldos

El catálogo e inventario propios se exportan en JSON, CSV y Excel bajo permiso explícito. Las hojas de cálculo protegen texto con apariencia de fórmula. El soporte de plataforma no puede descargar estas exportaciones en nombre de un tenant. Esta exportación no es una copia restaurable.

Pendientes: aprovisionar destino privado de respaldo, servicio de ejecución fuera de Vercel, cifrado y retención de copias, verificación y procedimiento de restauración en entorno aislado. No existe un botón que ejecute una restauración.

## Fase 6 · Variables

El aviso de licencia usa el valor local, el de la matriz o el valor global administrado por código. Un valor vacío hereda y cero desactiva únicamente el aviso anticipado. La vigencia y el plazo de gracia nunca se alteran desde esta pantalla. Los cambios quedan auditados. Datos regionales y operación enlazan a los formularios reales; falta integrar el catálogo amplio de variables solicitadas.

## Rutas y permisos

| Ruta | Permiso |
|---|---|
| GET `/licencia/mi-licencia/` | `saas.licencia` |
| GET/POST `/licencia/mi-plan/` | `saas.plan`, y `saas.solicitar` para crear |
| GET/POST `/licencia/mis-pagos/` | `saas.pagos` |
| GET/POST `/licencia/integraciones/api/` | `saas.api` |
| GET `/licencia/api/v1/productos/` | Clave API y derechos vigentes |
| GET `/licencia/api/v1/openapi.json` | Especificación pública de lectura |
| GET `/licencia/exportaciones/` y `catalogo.json`, `catalogo.csv` o `catalogo.xlsx` | `saas.exportar` |
| GET/POST `/licencia/variables/` | `saas.variables` |
| Ficha de empresa en Superadmin → licencia, solicitudes y conciliación | Superadministrador de plataforma |

Se extendieron el middleware y los permisos existentes para aplicar las restricciones desde el backend. Cuentas usa un servicio transaccional al guardar usuarios. Tienda consulta el mismo derecho de uso para nuevas órdenes. El menú y dashboard solo cambian para enseñar datos y operaciones implementadas.

## Migraciones y configuración de pruebas

`tenants.0012` a `tenants.0016` son aditivas. No cambian las licencias de empresas anteriores ni aplican cuotas API retroactivas. Instalar primero en un entorno de pruebas con `python manage.py migrate` y compilar estáticos según el entorno.

- `SAAS_API_HABILITADA=1` habilita la API en un entorno autorizado. El límite se configura en el plan antes de asignar una nueva suscripción y queda congelado en ella.
- `SAAS_PAGOS_CLAVE` requiere una clave Fernet administrada como secreto de infraestructura. Perder esa clave impide recuperar los comprobantes guardados. Mantenerla en el gestor de secretos y fuera del código.
- `SAAS_DIAS_AVISO_LICENCIA` es un ajuste Django con valor inicial 10. La configuración inferior solo ajusta el aviso.

La publicación conjunta sigue pendiente de los criterios de aceptación restantes. No se activaron servicios externos ni se ejecutaron migraciones de producción para este trabajo.

## Manifiesto de archivos

- `accounts/views.py`
- `docs/CONFIGURACION-SAAS.md`
- `erp_config/settings.py`
- `platform_admin/urls.py`
- `platform_admin/views.py`
- `security/privilegios.py`
- `templates/base.html`
- `templates/company/saas_api.html`
- `templates/company/saas_exportaciones.html`
- `templates/company/saas_licencia.html`
- `templates/company/saas_paginacion.html`
- `templates/company/saas_pagos.html`
- `templates/company/saas_plan.html`
- `templates/company/saas_variables.html`
- `templates/platform_admin/dashboard.html`
- `templates/platform_admin/empresa_detail.html`
- `templates/platform_admin/saas_licencia.html`
- `templates/platform_admin/saas_pagos.html`
- `templates/platform_admin/saas_solicitudes.html`
- `tenants/middleware.py`
- `tenants/migrations/0012_licencia_y_solicitudes.py`
- `tenants/migrations/0013_condiciones_suscripcion.py`
- `tenants/migrations/0014_api_catalogo.py`
- `tenants/migrations/0015_aviso_licencia.py`
- `tenants/migrations/0016_pago_manual.py`
- `tenants/models.py`
- `tenants/saas_api.py`
- `tenants/saas_models.py`
- `tenants/saas_pagos.py`
- `tenants/saas_services.py`
- `tenants/saas_views.py`
- `tenants/test_saas.py`
- `tenants/urls.py`
- `tienda/services.py`

## Validación

- 40 pruebas pasaron con SQLite aplicando las migraciones reales, en la suite de SaaS, asistente, registro y sucursales.
- 16 pruebas pasaron en la última suite focal con SQLite ligera. Incluyeron aislamiento de API y exportaciones, límite diario, revocación, comprobante cifrado, conciliación idempotente, cupo de usuarios y herencia del aviso.
- `makemigrations --check --dry-run` no detectó cambios adicionales. No se verificó concurrencia real en PostgreSQL, la pasarela de suscripción, la restauración ni la infraestructura de respaldos.

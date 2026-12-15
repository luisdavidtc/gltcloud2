# Asistente de configuración inicial

## Diagnóstico

El alta por programa ya crea empresa, dueño, módulos y licencia en una transacción. El dueño se identifica con los permisos de la empresa activa y cambia primero su contraseña temporal. La ficha comercial vive en `Empresa` y la configuración operativa y fiscal en `Company`.

Los formularios existentes manejan país, departamento, municipio, moneda, régimen e IVA. En esta copia los tres campos de ubicación se editan como texto. El impuesto al consumo existente en Inventario corresponde a compras. La parametrización contable de retenciones vive en Contabilidad y la pantalla de emisión electrónica del ERP señala que la integración DIAN está en desarrollo.

Configuración ya permite subir logos, ajustar impresión y editar consecutivos. El ERP tiene un ticket de 80 mm y un generador PDF compartido. El asistente utiliza ambos con datos de muestra. El PDF de muestra usa tamaño carta. Los PDFs existentes mantienen su tamaño habitual.

Clientes y los saldos de cartera y tesorería usan **Configuración → Migraciones**. Inventario tiene su propio importador. Cuentas por cobrar y pagar usan registros identificados como apertura, y tesorería crea un movimiento de apertura. El importador de inventario pone existencias iniciales al crear el producto y puede registrar ajustes posteriores. Ese flujo carece de un documento de apertura de Kardex por fecha de corte.

## Instalar en pruebas

Reemplaza los archivos del ZIP conservando sus rutas. La migración `tenants/0011_asistente_empresa.py` depende de `tenants/0010_programa_empresa.py`. Crea el registro del asistente por empresa y marca las empresas que ya existen como completadas. Esas empresas pueden abrirlo manualmente desde Configuración. El alta pública y el alta tradicional sin programa conservan su comportamiento.

```sh
python manage.py migrate
python manage.py collectstatic --noinput
```

Para revertir el esquema del asistente, lleva Tenants a `0010_programa_empresa` antes de retirar el código. El retroceso elimina el progreso del asistente.

## Probar manualmente

1. Desde **Superadministrador → Empresas**, crea una empresa por cada programa. Puedes elegir el plan inicial o conservar el plan de prueba. Verifica que el estado figure como **Pendiente**.
2. Ingresa como el dueño y cambia la contraseña temporal. Intenta abrir el Dashboard antes de completar Datos de la empresa. Confirma el NIT asignado y completa ubicación, contacto, moneda, régimen e IVA. Prueba cambiar el NIT desde el navegador y comprueba que el guardado conserva el asignado por la plataforma.
3. En **Identidad y documentos**, abre el formulario existente de Logos, sube una imagen y vuelve a la pestaña del asistente. Comprueba que el ticket de 80 mm y la vista previa tamaño carta se actualizan. Revisa que no haya una venta ni un consecutivo nuevo.
4. Desde **Importar información**, abre ambos importadores en sus pantallas existentes. Prueba una plantilla con una fila errónea y repite un archivo válido. Revisa sus avisos, totales y reglas de actualización o duplicados.
5. Guarda una fecha de corte en **Saldos iniciales**. Abre por separado Cuentas por cobrar, Cuentas por pagar y Caja y bancos. Confirma que el formulario precarga la misma fecha. Usa los lotes y los documentos de apertura existentes.
6. En Restaurantes, crea 12 mesas en Salón. Repite la acción y comprueba que no se crean mesas adicionales. Crea los primeros platos en Gestión de menú y usa Recetas para asociar insumos. En Tienda, Mayorista y Servicio técnico, comprueba que aparecen los enlaces de sus módulos activos.
7. Salta un paso opcional, cierra sesión y vuelve a entrar. Finaliza y revisa los pendientes en el Dashboard. Cambia el programa desde Superadministrador y comprueba que el Dashboard ofrece las tareas del programa nuevo y conserva el progreso anterior.
8. Prueba con una empresa creada antes de la migración y con un administrador sin marca de dueño. Verifica la apertura manual en el primer caso y el acceso restringido en el segundo. El superadministrador puede usar el asistente entrando por el modo soporte existente.

## Alcance de esta entrega

La validación persistente obligatoria cubre la identificación, los datos comerciales y fiscales que ya guarda `Company`. La activación DIAN, el INC de ventas y la configuración ampliada de retenciones siguen pendientes. Factura electrónica se puede dejar pendiente y el enlace abre Resolución y consecutivos.

La carga de logos, importaciones y altas operativas pasan por pantallas existentes. Se marca cada paso opcional como listo cuando el dueño confirma que terminó. Los importadores conservan sus validaciones y salidas actuales. Quedan pendientes el recorte de logos, un reporte descargable de errores agregado por el asistente y el documento de apertura de inventario integrado con Kardex. Los saldos de cartera y tesorería comparten la fecha que guarda el asistente.

El paso de restaurante crea mesas en lote. Los platos, las recetas, la configuración de cocina y los ajustes de atención existentes se abren desde el asistente. No se incluyó un nuevo motor de propina o INC. Domicilios GLT queda aplazado según lo acordado. Mayorista y Servicio técnico reutilizan los formularios disponibles, sin agregar reglas de precio o configuración de reparación nuevas.

## Archivos completos incluidos

- `accounts/views.py`
- `company/pdf_a4.py`
- `company/urls.py`
- `company/views.py`
- `company/views_migraciones.py`
- `dashboard/views.py`
- `docs/ASISTENTE-CONFIGURACION-INICIAL.md`
- `gastronomia/test_programa.py`
- `platform_admin/views.py`
- `platform_admin/views_programas.py`
- `static/css/onboarding.css`
- `static/js/onboarding.js`
- `templates/company/config.html`
- `templates/company/onboarding.html`
- `templates/company/onboarding_ticket.html`
- `templates/dashboard/index.html`
- `templates/platform_admin/empresa_list.html`
- `tenants/middleware.py`
- `tenants/migrations/0011_asistente_empresa.py`
- `tenants/models.py`
- `tenants/onboarding.py`
- `tenants/onboarding_documentos.py`
- `tenants/onboarding_forms.py`
- `tenants/onboarding_pasos.py`
- `tenants/services.py`
- `tenants/test_onboarding.py`

## Pruebas

La suite focal de SQLite verificó 15 pruebas de asistente, alta y operación gastronómica, y Migraciones. Incluye el bloqueo obligatorio, reanudación, NIT protegido, cuatro programas, fecha común de los tres flujos de saldos, mesas idempotentes, vistas previas sin ventas, pendientes, cambio de programa y permisos. La comprobación estática de JavaScript y la detección de cambios de esquema también pasaron.

La ejecución de regresión con migraciones completas aplicó el esquema y pasó 28 casos de asistente, registro de empresa, Gastronomía y Migraciones. La prueba focal adicional ejecutó el marcado de empresas existentes con datos de prueba.

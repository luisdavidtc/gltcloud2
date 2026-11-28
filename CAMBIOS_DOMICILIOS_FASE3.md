# Domicilios GLT — Fase 3: portal del domiciliario

## Cambios

- **Acciones móviles por estado.** Botones POST de al menos 48 px. El servidor acepta solo los pasos autorizados por `TRANSICIONES`. El siguiente paso se distingue de las salidas.
- **Evidencia.** Foto y nota disponibles en entrega, incidencia y rechazo. Entrega exige foto y coordenadas. Incidencia exige una nota. La geolocalización tiene un límite de diez segundos y permite reintentar o continuar sin ubicación cuando el paso lo admite. Los errores de validación conservan la nota.
- **Contacto y navegación.** Llamada y WhatsApp a partir del número colombiano del pedido. Google Maps recibe el punto del establecimiento antes de la recogida y el del cliente después. Usa la dirección si falta el punto. Waze requiere coordenadas.
- **Disponibilidad propia.** Interruptor protegido por CSRF. El servidor bloquea el cambio a no disponible mientras haya un servicio abierto y audita los cambios en `OperacionDomicilio`.
- **Servicios.** Secciones para el servicio actual y el historial, con estado, hora y dirección abreviada. El refresco, el banner y el control de sonido reutilizan el código de la Fase 2.
- **PIN opcional.** Cuatro dígitos visibles en el seguimiento del cliente mientras el servicio esté abierto. Se exigen para entregar cuando el servicio se creó con esa opción activa.

## Decisiones

- Se quitó el mapa incrustado del portal para reducir carga móvil. El portal usa las clases de Bootstrap del repositorio con estilos locales y los mapas se abren al tocar los enlaces.
- La asignación y el cambio de disponibilidad bloquean la misma fila del domiciliario antes de decidir. `disponibles()` sigue filtrando personas inactivas, no disponibles u ocupadas. Las vistas comprueban el usuario y la empresa del servicio.
- El código se cifra con Fernet (dependencia ya instalada), usando una clave derivada de `SECRET_KEY` y el token del servicio. Así el cliente puede leerlo y un volcado de la base de datos por sí solo no revela el PIN. El código no se incluye en eventos, avisos ni en la lista del portal.
- Los intentos se cuentan bajo bloqueo del servicio. Después de cinco códigos incorrectos, despacho puede emitir uno nuevo con motivo auditado. Esta recuperación conserva la evidencia y la validación del código. Los servicios anteriores y los nuevos al desactivar la opción no requieren PIN.
- `avanzar()` valida las coordenadas de entrega incluso cuando se llama fuera de la vista. Las pruebas anteriores ya aportaban coordenadas en las entregas válidas y se conservaron sin cambios.

## Migración

`tienda/migrations/0011_domicilios_portal.py` depende de `0010_domicilios_avisos` y añade cuatro campos con valores por defecto: la opción de PIN, el código cifrado, el contador de intentos y la nota de auditoría. Se generó con `makemigrations` y se aplicó a la copia SQLite extraída del ZIP. `python manage.py makemigrations --check --dry-run` devolvió `No changes detected`.

## Archivos

**Nuevos**

- `CAMBIOS_DOMICILIOS_FASE3.md`
- `static/css/domicilios_portal.css`
- `static/js/domicilios_portal.js`
- `tienda/migrations/0011_domicilios_portal.py`
- `tienda/tests_domicilios_fase3.py`

**Modificados**

- `INSTALACION-Domicilios-GLT.md`
- `tienda/domicilios_middleware.py`, `tienda/domicilios_models.py`, `tienda/domicilios_services.py`, `tienda/domicilios_views.py`, `tienda/urls.py`, `tienda/views_public.py`
- `templates/tienda/domicilios/asignacion.html`, `templates/tienda/domicilios/portal.html`, `templates/tienda/domicilios/portal_base.html`, `templates/tienda/domicilios/servicio.html`
- `templates/tienda/publica/_reparto.html`

## Pasos

1. Extrae el ZIP en la raíz de la instalación con Fase 2, respetando las rutas.
2. Ejecuta `python manage.py migrate` y `python manage.py collectstatic --noinput`.
3. Abre el portal por HTTPS y habilita el PIN por empresa si se necesita. La sección «Portal del domiciliario (Fase 3)» de la guía explica su recuperación.

## Pruebas

- `python manage.py test tienda.tests_domicilios_fase3 tienda.tests_domicilios_fase2 tienda.tests_domicilios_fase1 tienda.tests_domicilios_glt --settings=erp_config.settings_domicilios_pruebas`. 48 de 48 aprobadas en 25.968 s, incluidas las 41 anteriores y las 7 nuevas.
- `python manage.py test tienda --settings=erp_config.settings_domicilios_pruebas`. 188 ejecutadas en 85.941 s, 186 aprobadas y 2 fallos. Los dos fallos preexistentes de permisos devuelven 302 y esperan 403:
  - `tienda.tests_temas.ConfiguracionDePagosTests.test_solo_el_admin_y_solo_de_su_empresa`
  - `tienda.tests_temas.PermisosTests.test_un_vendedor_no_puede_cambiar_el_tema`
- Prueba de humo en Chrome (Chromium) con DevTools Protocol a 390×844. Se pulsaron los pasos, se simuló la ubicación, se verificó el banner y su botón de actualización, y se completó la entrega con foto. Se denegó el permiso antes de entregar y se reintentó sin volver a adjuntar la foto. En SQLite se verificaron las coordenadas del paso inicial y de la entrega, y el JPEG guardado. Playwright no estaba instalado.
- Entorno de verificación con Django 5.1.15 y Python 3.13.14.

## Límites conocidos

- La ubicación automática depende de permisos del dispositivo y de un origen seguro. Sin JavaScript puedes avanzar en los pasos básicos y reportar una incidencia. La entrega desde el portal requiere JavaScript para capturar las coordenadas.
- Si el servidor devuelve un error, el navegador exige seleccionar de nuevo la foto y volver a digitar el PIN. Si solo falla la captura de ubicación en el cliente, la foto seleccionada sigue en el formulario.
- Se usó SQLite para verificar la migración y las pruebas de Django. Quedaron sin verificar PostgreSQL en producción, Python 3.12, un celular físico, el sonido audible y los destinos externos abiertos desde el portal.

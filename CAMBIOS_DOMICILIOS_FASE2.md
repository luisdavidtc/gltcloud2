# Domicilios GLT — Fase 2: comunicación

## Cambios
- **Avisos por destinatario** (`NotificacionDomicilio.destinatario`): domiciliario, administración (admin y gerente) y cliente. Matriz en `INSTALACION-Domicilios-GLT.md`. El cliente no recibe repetidos al reasignar ni al reanudar una incidencia.
- **Cambio de comportamiento:** el domiciliario ya no recibe avisos de sus propios cambios de estado (antes se enviaba un correo por cada paso que él mismo hacía).
- **Textos por destinatario** en `enviar_avisos_domicilio` (`componer`). WhatsApp reutilizable: plantilla del domiciliario y plantilla opcional del cliente (`DOMICILIOS_WHATSAPP_PLANTILLA_CLIENTE`).
- **Seguimiento público** del reparto en la página del pedido (`_reparto.html`, ruta `pedido_reparto`), con refresco cada 30 s y el estado principal sincronizado. Solo expone el primer nombre del domiciliario.
- **Panel «Requiere atención»** (`domicilios_alertas`): incidencias y envíos sin domiciliario, con refresco cada 20 s.
- **Portal del domiciliario:** refresco cada 15 s, banner de cambio en el detalle y sonido/vibración opcionales (`static/js/domicilios_refresco.js`).

## Migración
`tienda/migrations/0010_domicilios_avisos.py` (aditiva): campo `destinatario` (por defecto `repartidor`, así que los avisos existentes no cambian) y restricción única `(evento, canal, destino)` en lugar de `(evento, canal)`. Probada sobre una copia de tu `db.sqlite3` junto con la 0009.

## Archivos
Nuevos: `tienda/migrations/0010_domicilios_avisos.py`, `tienda/tests_domicilios_fase2.py`, `templates/tienda/domicilios/_alertas.html`, `templates/tienda/publica/_reparto.html`, `static/js/domicilios_refresco.js`.
Modificados: `tienda/domicilios_models.py`, `domicilios_services.py`, `domicilios_views.py`, `tienda/urls.py`, `tienda/urls_publicas.py`, `tienda/views_public.py`, `tienda/management/commands/enviar_avisos_domicilio.py`, `templates/tienda/domicilios/{panel,portal,portal_base,servicio}.html`, `templates/tienda/publica/pedido.html`, `INSTALACION-Domicilios-GLT.md`.

## Pasos
1. Copia los archivos respetando las rutas (este paquete incluye los cambios de la Fase 1 en los archivos compartidos).
2. `python manage.py migrate` y `python manage.py collectstatic --noinput`.
3. Verifica que el comando `enviar_avisos_domicilio` esté programado cada minuto y que el correo de producción esté configurado.
4. Opcional: configura la plantilla de WhatsApp del cliente.

## Pruebas
`python manage.py test tienda.tests_domicilios_fase2 tienda.tests_domicilios_fase1 tienda.tests_domicilios_glt --settings=erp_config.settings_domicilios_pruebas` (41 pruebas). La suite completa de `tienda` (181) solo falla en los 2 casos de `tests_temas` que ya fallaban antes. Además se probó en Chromium: seguimiento público que avanza hasta «entregado» sin pitidos, panel que pita al aparecer una alerta y no al desaparecer, portal con servicio nuevo y banner al cancelar un servicio.

## Límites conocidos
- Sin correo del cliente (es opcional en el checkout) y sin plantilla de WhatsApp, el cliente solo cuenta con la página de seguimiento.
- Las alertas del panel solo se actualizan con el panel abierto; fuera de él, el respaldo es el correo.
- Los avisos a administración son solo por correo.

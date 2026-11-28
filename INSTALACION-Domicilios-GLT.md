# Domicilios GLT

## Instalar en una copia del ERP

1. Extrae el paquete en la raíz de GLT, conservando las rutas. Verifica que tu copia tiene las migraciones de Usuarios y Tienda anteriores a Domicilios, incluida la de cupones 0006 de Tienda.
2. Ejecuta `python manage.py migrate` con la configuración normal de tu ERP. Si sirves archivos estáticos desde staticfiles, ejecuta `python manage.py collectstatic --noinput`. Reinicia el servidor.
3. Abre **Tienda online → Domicilios GLT** como administrador. Configura la ciudad y dirección de recogida (marca el local en el mapa), las condiciones, las zonas y los domiciliarios. El panel muestra una **lista de verificación**: el módulo solo se puede activar cuando el local tiene ubicación, hay al menos una zona activa y un domiciliario activo, y el envío está habilitado en la configuración de la tienda.
4. Los domiciliarios entran por el inicio de sesión normal de GLT con sus propias credenciales. Su cuenta abre el portal de reparto. Utiliza HTTPS para la geolocalización móvil y para los enlaces de seguimiento.

## Flujo operativo

- Al finalizar el pedido, el cliente elige una ciudad. Recoger en el establecimiento requiere que sea la ciudad de la tienda y que la recogida esté habilitada. El envío requiere un barrio cubierto, dirección, indicaciones y coordenadas. Puede usar la ubicación del dispositivo o ingresar coordenadas. La tienda verifica la cobertura en el servidor antes de reservar stock.
- En **Pedidos**, marca el pedido con envío como **Listo para entregar**. Selecciona **Solicitar recogida** y elige un domiciliario disponible. Si el pedido es de pago en línea, el pago tiene que estar aprobado.
- El domiciliario acepta o rechaza el servicio desde su portal. Al recoger el pedido, la tienda lo marca como **Enviado**. Al confirmar la entrega con foto y ubicación, queda **Entregado**, habilitando el flujo de facturación existente según caja y permisos.
- El despacho se puede cancelar o reasignar antes de recoger la mercancía. Después, se registra una incidencia para que el despachador revise y reanude el servicio. Cancelar el despacho conserva el pedido. La anulación del pedido continúa su flujo habitual una vez cerrado el despacho.
- La tarifa calculada por ciudad o barrio queda guardada como dato operativo del domicilio. No incrementa el total cobrado al cliente. Así el importe de Wompi y el de la factura conservan su comportamiento actual.
- El mapa muestra los puntos de recogida y entrega. Para servicios activos, muestra la última ubicación registrada en un evento cuando existe. No hay rastreo GPS continuo. El único proveedor es OpenStreetMap (Leaflet se sirve desde `static/vendor/leaflet`, sin CDN).

## Activar notificaciones

- Para correo, configura el SMTP que ya usa GLT y habilita el canal en Domicilios GLT.
- Para WhatsApp, vincula el remitente de la empresa con la cuenta de **WhatsApp Business Cloud API**. Usa las variables existentes `WHATSAPP_CLOUD_TOKEN`, `WHATSAPP_CLOUD_PHONE_ID` y `WHATSAPP_CLOUD_API_VERSION`. El número principal de WhatsApp en Configuración debe coincidir con el remitente registrado en Meta.
- Configura `DOMICILIOS_BASE_URL` con el origen HTTPS público de tu ERP y `DOMICILIOS_WHATSAPP_PLANTILLA` con el nombre de una plantilla de utilidad aprobada en Meta. El cuerpo debe aceptar cinco variables posicionales en este orden: número de pedido, estado, dirección de recogida, dirección de entrega y enlace al servicio. Configura `DOMICILIOS_WHATSAPP_IDIOMA` con el código exacto de la plantilla aprobada.
- Agenda `python manage.py enviar_avisos_domicilio` cada minuto en el programador del servidor, por ejemplo cron o el Programador de tareas de Windows. Cada ejecución procesa un lote. Los fallos se reintentan hasta cinco veces. El resultado queda en el historial del servicio. El enlace exige autenticación y pertenencia al servicio.

## Pruebas

Ejecuta `python manage.py test tienda.tests_domicilios_glt tienda.tests.PedidosEInventarioTests --settings=erp_config.settings_domicilios_pruebas`. Esa configuración crea tablas en SQLite en memoria y utiliza correo en memoria para aislar las pruebas de las migraciones históricas del ERP y de los servicios externos. Utiliza la configuración normal para ejecutar las migraciones de instalación.

Verifica en tu entorno HTTPS la experiencia móvil, cámara, GPS, carga de mapas y entrega real por SMTP y Meta antes de habilitar domicilios para tus clientes.

## Cobertura de entregas (Fase 1)

El cliente marca el punto de entrega en un mapa (o usa su ubicación); ya no ve campos de latitud y longitud. El servidor valida siempre la ubicación:

1. Debe estar dentro de Colombia.
2. Si la zona tiene **límites** (polígono encontrado con el buscador de zonas), el punto debe quedar dentro.
3. Si la zona tiene **centro y radio** (clic en el mapa de zonas), el punto debe quedar dentro del radio.
4. Si la zona no tiene ninguna de las dos, se aplica la **distancia máxima desde el local** (por defecto 30 km, editable en la configuración; requiere la ubicación del local).

Si el punto queda fuera de la zona del barrio, se prueba con la zona de toda la ciudad. El buscador de direcciones y de zonas sigue requiriendo `DOMICILIOS_GEOCODER_URL`; sin él, se pueden definir las zonas con centro y radio.

`DOMICILIOS_GOOGLE_MAPS_KEY` ya no se usa y puede eliminarse de `settings.py`. Los mapas base de `tile.openstreetmap.org` tienen política de uso justo: para mucho tráfico, usa un proveedor de teselas propio.

## Avisos y seguimiento (Fase 2)

Cada evento genera avisos por destinatario (se envían con `python manage.py enviar_avisos_domicilio`, programado cada minuto):

| Evento | Domiciliario | Administración (admin y gerente) | Cliente |
|---|---|---|---|
| Asignado | sí | no | sí (solo la primera vez) |
| Reasignado, cancelado, incidencia revisada | sí | no | no |
| Rechazado, incidencia | no (lo provocó él) | sí | no |
| En camino | no | no | sí (una vez) |
| Entregado | no | sí | sí |

- El domiciliario ya no recibe avisos de sus propios cambios.
- Administración recibe solo correo. El cliente recibe correo si lo dejó en el checkout (es opcional); por WhatsApp solo si configuras `DOMICILIOS_WHATSAPP_PLANTILLA_CLIENTE` con una plantilla aprobada por Meta de 4 variables: `{{1}}` nombre, `{{2}}` pedido, `{{3}}` mensaje, `{{4}}` enlace de seguimiento. Usa el mismo idioma y remitente que el aviso del domiciliario.
- Los interruptores «Notificar por correo / WhatsApp» de la configuración aplican a todos los destinatarios.
- **Seguimiento del cliente:** la página pública del pedido de envío muestra los pasos (listo, asignado, recogido, en camino, entregado), el primer nombre del domiciliario y se actualiza sola cada 30 s. Nunca muestra notas, fotos, ubicación, apellido ni datos de contacto del domiciliario; una incidencia se presenta como un contratiempo genérico.
- **Panel «Requiere atención»:** incidencias abiertas y envíos listos sin domiciliario (indicando si el último lo rechazó). Se actualiza cada 20 s sin recargar.
- **Portal del domiciliario:** la lista se actualiza cada 15 s y, en el detalle, un banner avisa si el servicio cambió (por ejemplo, si lo cancelan o reasignan). Con «Activar sonido de avisos» suena un pitido, vibra el teléfono y parpadea el título de la pestaña cuando hay algo nuevo. Los navegadores exigen un toque en la página para permitir sonido; si el domiciliario no lo activa, igual recibe la vibración y el aviso visual. Los avisos por correo o WhatsApp siguen siendo el respaldo cuando la app no está abierta.

## Portal del domiciliario (Fase 3)

1. Aplica la migración 0011 con `python manage.py migrate` usando la configuración habitual del ERP. Publica los archivos estáticos con `python manage.py collectstatic --noinput`.
2. Abre el portal desde el celular por HTTPS e inicia sesión como domiciliario. El encabezado muestra tu disponibilidad. Usa el interruptor para recibir o dejar de recibir asignaciones. Mientras tengas un servicio abierto, incluso en incidencia, no puedes pasar a «No disponible».
3. Abre «Servicio actual» y confirma el paso que corresponda. «Cómo llegar» abre Google Maps con el destino del paso y ofrece Waze si hay coordenadas. «Llamar» y «WhatsApp» usan el número colombiano del pedido.
4. Autoriza la ubicación del sitio cuando el portal la solicite. Para entregar, adjunta una foto y confirma desde el punto de entrega. Si el navegador deniega el permiso, actívalo en los ajustes del sitio y del dispositivo. Puedes reintentar o reportar una incidencia. Los pasos básicos siguen funcionando con formularios POST si se desactiva JavaScript.

### Código de entrega opcional

- En **Domicilios GLT → Configuración de domicilios**, marca «Solicitar código de entrega a nuevos servicios». La opción empieza apagada y cada servicio conserva la política que tenía al asignarse.
- El cliente consulta el código de cuatro dígitos en su enlace de seguimiento y lo comparte al recibir el pedido. El domiciliario lo digita al confirmar la entrega, junto con la foto y la ubicación.
- Tras cinco códigos incorrectos, despacho puede emitir uno nuevo en «Solicitar recogida» del pedido, registrando un motivo. El cliente verá el código nuevo cuando se actualice el seguimiento. La renovación reinicia los intentos y conserva la exigencia de foto y ubicación.
- Usa una `SECRET_KEY` privada y estable. El código se cifra con una clave derivada de ella. Después de cambiarla, despacho puede renovar los códigos pendientes que queden ilegibles.

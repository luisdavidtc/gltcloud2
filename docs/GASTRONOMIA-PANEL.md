# Panel de Restaurantes y Gastronomía

## Diagnóstico

La revisión base `b05eed2` ofrecía enlaces a salón, menú, recetas, lotes y configuración. El sistema guarda modalidades por empresa, mesas, pedidos de salón y comandas enviadas por estación. Los registros de comanda indican el envío, pero carecen de un estado de preparación y una hora de finalización. El borrador gastronómico genérico vive en sesión y no representa un pedido para despacho. La rama revisada tampoco tiene una vista gastronómica operativa para recogida, domicilios o mermas que pueda enlazarse desde este panel.

El POS ya maneja productos, cantidades, medios de pago, caja, documento y descuento de inventario. Usuarios y Roles y privilegios ya verifican el alcance de empresa. El inicio de sesión ya limita intentos fallidos. La política general de contraseñas rechaza claves exclusivamente numéricas.

## Cambios

- Encabezado con las modalidades del local, sección operativa separada de configuración y accesos a los módulos existentes.
- El salón se muestra para mesa, cafetería o bar cuando está activado. Sin modalidades configuradas se conserva el acceso al salón si ya estaba activo. Cafetería, panadería, mostrador, comidas rápidas, autoservicio y venta ambulante pueden abrir el POS si están autorizados. Con venta ambulante como única modalidad, Venta rápida es el único acceso operativo del panel.
- La vista muestra ocupación, cuentas solicitadas, comandas enviadas a cocina de pedidos abiertos y el tiempo medio desde el envío. Ese promedio mide antigüedad y no tiempo efectivo de preparación.
- La lista presenta hasta 20 pedidos abiertos por antigüedad. Los usuarios sin permiso de configuración solo reciben el detalle de sus pedidos; el total de ocupación sigue el acceso al mapa existente.
- El fragmento se actualiza cada 12 segundos sin almacenar respuestas en caché. Los cronómetros se redibujan cada segundo y usan 10 y 20 minutos como umbrales. Una interrupción conserva los datos recibidos e informa de la conexión. Se pausa el refresco si la pestaña está oculta o si el foco está dentro de la lista.
- Las alertas vienen de stock mínimo y lotes con existencias que vencen durante los próximos siete días. Se aplican permisos y filtros de la empresa activa.
- Se enlazan la gestión existente de usuarios y la matriz de privilegios del dueño. El diseño reutiliza Bootstrap, componentes y variables del tema GLT Cloud.

## Archivos completos

- `gastronomia/panel.py` — navegación y consultas del panel.
- `gastronomia/views.py` — vista autenticada y fragmento de actualización.
- `gastronomia/tests.py` — pruebas de modalidades, permisos y aislamiento.
- `gastronomia/test_panel_pos.py` — recorrido de venta ambulante por POS, documento e inventario.
- `templates/gastronomia/panel.html` — vista principal.
- `templates/gastronomia/panel_en_vivo.html` — tarjetas, pedidos y alertas.
- `static/css/gastronomia-panel.css` — distribución y estilos locales.
- `static/js/gastronomia-panel.js` — actualización, cronómetros y estado de conexión.
- `docs/GASTRONOMIA-PANEL.md` — esta guía.

Aplica sobre `b05eed2` o integra el cambio con la revisión actual. No requiere migraciones, credenciales ni variables de entorno nuevas. La entrega no se publicó.

## Pruebas

Se ejecutaron Gastronomía, el inicio de sesión por contraseña y una prueba de navegador en Chromium. Se comprobaron modalidades individuales y combinadas, acceso directo sin privilegios, aislamiento, venta con documento POS y descuento de stock, umbrales, refresco sin recarga y desconexión. La navegación en Chromium se verificó a 1440 px en tema claro, 850 px en oscuro y 390 px en claro. Las pruebas de concurrencia para PostgreSQL se omitieron en SQLite.

La suite ampliada de POS tiene tres errores `KeyError: 'nequi'` con la configuración rápida local, reproducidos también en la revisión base con el mismo comando. El recorrido específico de venta ambulante usa el medio de pago efectivo y comprueba persistencia y stock.

## Prueba manual

1. En una empresa de pruebas activa Cafetería y Venta ambulante junto con Salón. Abre una mesa, agrega platos y envía una comanda a Cocina. Revisa ocupación, pedido y tiempo de envío.
2. Activa únicamente Venta ambulante. Abre Venta rápida, cobra desde una caja abierta y consulta el documento de venta y la existencia del producto.
3. Usa un operador con pedidos propios y otro sin acceso al panel. Verifica las rutas y cambia de empresa para comprobar el aislamiento.
4. Abre el panel en tema claro y oscuro y en pantallas pequeñas. Interrumpe la red tras cargar y espera el aviso de conexión.
5. Entra como dueño y comprueba los enlaces a Personal y accesos y Roles y privilegios.

## Pendientes

- Alta con credenciales automáticas o personalizadas y entrega de una sola vez, copia e impresión, restablecimiento por el dueño, permisos individuales y asignación de inicio por cargo. El alta distribuida con clave numérica tiene un conflicto con la política vigente de contraseñas; el cambio de esa política no forma parte de este paquete.
- Interfaz dedicada de venta rápida como en el boceto. El acceso actual abre el POS real.
- Estado de preparación, espera efectiva, recogidas, domicilios, mermas y alertas de recogida. El panel deja estas superficies fuera cuando carece de un flujo verificable en la rama revisada.
- Las pruebas cubren el documento interno del POS. No se probó emisión electrónica ante DIAN ni operación en producción.

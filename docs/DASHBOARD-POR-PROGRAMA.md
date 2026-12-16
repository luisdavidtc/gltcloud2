# Dashboard por programa · GLT Cloud

## Diagnóstico

La versión de partida calculaba ventas del día, ventas del mes, ventas completadas, inventario mínimo y reparaciones con consultas separadas para todas las empresas, aunque el programa no utilizara ese módulo. Las consultas se filtraban por la empresa activa. El gráfico reservaba la utilidad al dueño y descontaba los gastos confirmados. La tarjeta mensual mostraba la ganancia registrada en ventas. Esas dos definiciones se conservan.

Las sucursales se resuelven como empresas en el contexto de sesión. El Dashboard usa ese mismo alcance, verifica módulos y permisos en el servidor y limita las ventas del cajero a las registradas por su propio usuario. El caché de 30 segundos aplica al gráfico y se separa por empresa, usuario, rol, visibilidad de utilidad, fechas y zona horaria. La autorización se comprueba antes de consultar el caché.

## Indicadores disponibles

- **Restaurantes y Gastronomía.** Mesas ocupadas, cuentas solicitadas, inventario bajo y platos vendidos. Las ventas por canal usan la relación con la cuenta de mesa. Las ventas sin una relación verificable figuran como «Canal no registrado».
- **Tienda sencilla.** Caja del usuario, inventario bajo, ventas completadas y productos más vendidos. Las ventas completadas no se presentan como facturas electrónicas emitidas.
- **Mayorista.** Cartera activa, créditos vencidos e inventario bajo.
- **Servicio técnico.** Equipos en reparación, órdenes reparadas listas para entregar, garantías registradas y técnico asignado con mayor número de órdenes abiertas.
- **Resultados y periodos.** Ventas del día y del mes, ganancia mensual para el dueño y ticket promedio. El selector ajusta el ticket, el ranking y la distribución. Las tarjetas explícitamente diarias o mensuales conservan su periodo. La comparación del mes usa el mismo tramo del mes previo. Si la base anterior es cero, se omite el porcentaje.

Esta rama carece del estado de preparación necesario para las cifras de cocina, de seguimiento de recogidas y despachos, de un promedio histórico de costo de alimentos y de marcas temporales para medir la espera desde la solicitud de cuenta. Se omiten esas métricas y las de cupos agotados y pedidos mayoristas pendientes de despacho. La etiqueta de crédito vencido proviene de las condiciones de cartera. No se integraron domicilios.

## Archivos

Rutas completas desde la raíz de gltcloud2.

| Ruta | Acción |
| --- | --- |
| `dashboard/indicadores.py` | Crear |
| `dashboard/views.py` | Reemplazar |
| `dashboard/tests.py` | Reemplazar |
| `templates/dashboard/index.html` | Reemplazar |
| `templates/dashboard/indicadores.html` | Crear |
| `templates/dashboard/tarjetas.html` | Crear |
| `templates/dashboard/asistente_glt.html` | Reemplazar |
| `templates/base.html` | Reemplazar |
| `static/css/dashboard-programa.css` | Crear |
| `static/css/styles.css` | Reemplazar |
| `static/css/asistente-glt.css` | Reemplazar |
| `static/js/dashboard-programa.js` | Crear |
| `docs/DASHBOARD-POR-PROGRAMA.md` | Crear |

No hay migraciones, nuevos permisos ni variables de entorno. La vista mantiene la URL actual. El fragmento se obtiene con `?fragmento=1` y las cifras pueden cargarse sin JavaScript con `?vista=completa`. El gráfico conserva Chart.js y ofrece una tabla accesible si la biblioteca no está disponible.

El ZIP se preparó sobre el commit `2a3b420`. Antes de reemplazar archivos en una revisión posterior, compara especialmente `templates/base.html` y `static/css/styles.css` para conservar otros cambios de tu rama. Aplica el proceso habitual de publicación de archivos estáticos del proyecto.

## Pruebas ejecutadas

- Nueve pruebas Django del Dashboard y Asistente pasaron. Cubren los cuatro programas, módulos inactivos, permisos de utilidad, datos de cajero, separación de empresas y sucursales, periodos, comparaciones con ventas de prueba y carga en dos fases.
- Una comprobación en Chromium local pasó en escritorio de 1440 px en tema claro, tableta de 850 px en tema oscuro y móvil de 390 px en tema claro. Validó columnas 4/2/1, dimensiones iguales de 56/56/46 px, mismo color, visibilidad de etiqueta al enfocar, apertura del Asistente y ausencia de desplazamiento horizontal. Se bloquearon recursos externos en esta comprobación. No se midió el gráfico con CDN ni el contraste con una herramienta especializada.
- Pasaron `node --check static/js/dashboard-programa.js` y `git -c core.whitespace=cr-at-eol diff --check`.
- La prueba de cifras compara los agregados con ventas controladas. Queda pendiente conciliación con reportes en una base de datos de operación y validación de estados de todas las pantallas del ERP.

### Rendimiento local

Mediana de 12 solicitudes por ruta, tras calentamiento, con cliente Django, SQLite y 100 ventas de prueba. Se mide respuesta del servidor. Las dos peticiones nuevas suman aproximadamente 25,8 ms de servidor en esta prueba. El primer contenido quedó disponible antes y las cifras completas llegan en una segunda petición.

| Ruta | Mediana | Consultas |
| --- | ---: | ---: |
| Dashboard anterior completo | 18,76 ms | 36 |
| Dashboard nuevo, estructura | 13,95 ms | 28 |
| Dashboard nuevo, fragmento | 11,82 ms | 16 |
| Dashboard nuevo, vista completa sin JavaScript | 25,64 ms | 37 |

## Verificación manual

1. En un ambiente de pruebas, asigna un programa distinto a cada una de cuatro empresas y activa sus módulos correspondientes.
2. Entra como dueño de cada empresa y abre Dashboard. Registra ventas en dos fechas y verifica el ticket y el ranking al cambiar Hoy, Semana y Mes. Usa 7 y 30 días para el gráfico y verifica los totales con el reporte de ventas.
3. En restaurante, abre una mesa, solicita la cuenta y cobra desde Salón. Comprueba ocupación, cuentas solicitadas y la clasificación de la venta. En tienda, abre tu caja y comprueba su estado. En mayorista, crea un crédito activo y otro vencido. En servicio técnico, asigna órdenes y marca una como reparada.
4. Entra como cajero en cada empresa. Registra una venta propia y compara con una venta de otro usuario. Comprueba que solo aparezcan sus ventas y su caja cuando esa tarjeta esté habilitada. Verifica que la utilidad tampoco llegue en el fragmento HTML.
5. Usa el selector de sucursal existente. Comprueba el cambio de cifras y verifica que retirar un módulo suprima sus tarjetas. Navega por teclado hasta Ayuda y Asistente. Repite en claro, oscuro y móvil.

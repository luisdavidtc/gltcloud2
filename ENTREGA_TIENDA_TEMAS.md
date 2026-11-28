# ENTREGA — Sistema multitienda con temas visuales seleccionables

## Arquitectura (tres capas)
1. **Núcleo compartido (sin cambios de reglas):** `tienda/services.py` sigue siendo la única lógica comercial
   (productos publicados, precios, stock, carrito, pedidos, venta, módulo/licencia). Se le agregaron SOLO helpers de
   lectura para la portada: `categorias_con_productos`, `categorias_inicio`, `novedades`, `destacados`,
   `banners_inicio`, `disponibilidad`, `restaurar_tema`. Todos parten de `productos_publicados(empresa)`.
2. **Componentes compartidos:** `templates/tienda/componentes/` (tarjeta de producto, buscador, categorías visuales,
   banner principal/laterales, bloque de productos, paginación, contacto, navegación móvil, hero predeterminado).
   `tienda/presentacion.py` arma el contexto de tema y anota productos; lo usan la tienda pública y la vista previa.
3. **Temas:** registro en `tienda/temas.py` (paleta, tipografía, plantillas) + carpeta `templates/tienda/temas/<codigo>/`
   (`header`, `footer`, `inicio`, `catalogo`) + `static/tienda/css/tema_<codigo>.css`. Agregar un tema = una entrada
   en el registro + su carpeta + su CSS; no se toca ninguna vista ni servicio.

Rutas públicas: sin cambios. `/tienda/<slug>/` muestra la portada del tema; con búsqueda, categoría, `?page=` o
`?ver=catalogo` muestra el listado. Nueva: `/tienda/<slug>/seguimiento/` (pegar el código del pedido).

## Temas terminados (los 4, con composición propia)
- **Comercial dinámico** (predeterminado): franja superior, encabezado oscuro con buscador amplio, barra de acento,
  banner principal + 2 secundarios, categorías circulares, banner promocional, destacados y novedades.
- **Minimalista premium:** encabezado centrado, categorías en lista con filetes, imágenes 4:5 grandes, sin marcos.
- **Industrial y mayorista:** búsqueda protagonista, cintas de advertencia, fichas de línea con contador, listado con
  filtros laterales y filas compactas.
- **Catálogo lifestyle:** hero redondeado, categorías en arco, bloques promocionales, tarjetas suaves, pie editorial.
El rojo/negro es solo el valor inicial del comercial; cada empresa puede cambiar colores y tipografía.

## Configuración nueva por empresa (`TiendaConfig` + 3 tablas)
Campos: `tema`, `usar_colores_del_tema`, `tipografia`, `mensaje_promocional`, `texto_pie`, `instagram_url`,
`facebook_url`, `tiktok_url`, `mostrar_barra_superior`, `mostrar_contacto_encabezado`, `mostrar_categorias_inicio`,
`mostrar_destacados`, `mostrar_novedades`. Tablas: `TiendaBanner` (principal/secundario/promocional),
`TiendaCategoriaDestacada`, `TiendaProductoDestacado` (solo referencia al `ProductoEmpresa`; precio/stock/imagen
siempre del inventario). Reutiliza los existentes: nombre, eslogan, descripción, logo, colores, contacto.
La selección vive en la fila de la empresa; nada global, ni cookie, ni sesión.

## Panel de administración (Tienda online → Diseño de tienda)
Pestañas: Tema · Identidad visual · Página de inicio · Banners · Categorías · Contacto. Selección con tarjetas,
"En uso", vista previa por tema (solo lectura, ver abajo), restaurar valores del tema (no borra banners, logo ni textos),
estrella para destacar productos en Catálogo online. Solo rol admin y módulo activo; todo se busca en `request.empresa`.

## Migraciones
`tienda/migrations/0002_temas_visuales.py`: solo `AddField`/`CreateModel` + un paso de datos: las empresas que ya
habían cambiado sus colores quedan con `usar_colores_del_tema=False` (conservan su paleta); las de fábrica pasan a la
paleta del tema. Probada sobre una copia de `db.sqlite3` (1 configuración y 1 pedido intactos).
`makemigrations --check`: sin cambios pendientes.

## Pruebas
- `python manage.py test tienda` → **75 OK** (27 previas + 48 nuevas en `tienda/tests_temas.py`).
- Suite del proyecto por apps (accounting … tenants, tienda) → **301 OK**, 3 omitidas.
- Cubren: tema predeterminado, selección/persistencia, dos empresas con temas distintos, aislamiento (banners,
  categorías, destacados, paleta), roles, módulo apagado, vista previa sin efectos, carrito/pedido sin sobreventa con
  los 4 temas, enlaces peligrosos, optimización de imagen, seguimiento y migración de datos.
- Verificación visual con Chromium (escritorio 1360 px y móvil 390 px, 4 temas, inicio y listado): sin errores JS ni
  desbordamiento horizontal. Se detectaron y corrigieron 3 defectos (buscador móvil, imágenes verticales, menú lifestyle).

## Cómo seleccionar y ver los temas
1. Superadmin: módulo "Tienda Online" activo para la empresa. 2. Admin de la empresa: Tienda online → Diseño de tienda.
3. En "Tema": **Vista previa** en cada tarjeta (permite alternar Inicio/Catálogo y de tema), luego **Usar este tema**
   (o "Guardar tema"). 4. La tienda en `/tienda/<slug>/` (debe estar abierta en Configuración).
Aplicar migración: `python manage.py migrate tienda`.

## Decisiones y límites (leer)
- **Vista previa:** datos reales de la empresa; si no tiene productos publicados usa ejemplos rotulados, solo en la
  previa. El contenido se renderiza `inert` (sin enlaces ni formularios activos); no crea pedidos ni toca stock.
- **Publicación:** se mantiene el mecanismo existente (los cambios se aplican al guardar; la tienda se abre/cierra con
  "Tienda abierta al público"). No hay borrador/publicar por separado.
- **Cambio visible para empresas existentes:** el tema predeterminado nuevo (comercial) reemplaza el aspecto anterior
  de la portada; sus colores propios se conservan.
- Producto, carrito, checkout y pedido usan el mismo diseño para todos los temas (encabezado, pie, colores y
  tipografía del tema); no tienen composición propia por tema.

## Pendiente / no hecho
- Orden de productos destacados y de banners: por número de orden / creación; no hay arrastrar y soltar.
- Tipografías: pilas del sistema (sin fuentes web).
- No se auditó accesibilidad con herramienta automática (se calculó contraste del texto sobre colores de marca, hay
  foco visible y enlace "Saltar al contenido"). No se probó en Safari/dispositivos reales.
- El carrusel, el menú de categorías y el panel móvil usan el JS de Bootstrap desde CDN (misma dependencia que ya tenía
  la tienda).
- Los scripts sueltos de la raíz (`test_correo_aislado.py`, `test_pos_api_aislado.py`) impiden `manage.py test` sin
  argumentos (ya era así); usar la ejecución por apps.


---
## Segunda ronda — rediseño "estilo Shopify" (sin migraciones nuevas)
Motivo: los temas iniciales se veían planos. Se elevó el nivel de diseño siguiendo los patrones de las tiendas Shopify.

**Portada**
- Hero más alto con titular grande y botón; **portada predeterminada** (si la empresa no sube banners) con collage de
  fotos REALES de sus productos y botones "Comprar ahora" / "Escríbenos".
- **Categorías con foto**: la propia o, si no tiene, la de un producto real publicado de esa categoría.
- **Franja de beneficios** derivada solo de la configuración real (recogida, envío, WhatsApp, pagos, existencias al día):
  no inventa promesas. **Banda de contacto por WhatsApp** (solo si hay número).
- Se reutiliza el banner único de la tienda anterior (`TiendaConfig.banner`) como principal si no hay banners nuevos.
- Encabezado fijo en escritorio (y móvil en minimalista/lifestyle); la franja superior se desplaza.

**Catálogo**: tarjetas con zoom al pasar el mouse, títulos a 2 líneas, insignia "Nuevo" (habilitado en los últimos 21 días),
**orden** (nombre, recientes, precio ↑/↓, con lista blanca) y contador de productos; la paginación conserva el orden.

**Ficha de producto** (nueva): migas, galería grande, precio, disponibilidad, selector de cantidad +/−, "Agregar al
carrito", "Preguntar por WhatsApp" con el producto en el mensaje, garantías, acordeones (descripción, entrega, pagos de
la configuración) y **"También te puede gustar"** (misma categoría y empresa).
**Carrito** en dos columnas con foto, cantidades, resumen y botón de finalizar (mismos formularios y rutas).

**Verificación**: 4 temas × escritorio/móvil, sin errores JS ni desbordamiento horizontal. Defectos hallados y
corregidos: botones con texto ilegible por herencia de color, tarjetas de categoría industrial que desbordaban en móvil.

**Decisiones**: sin "compra rápida" sobre la imagen (se mantiene el botón visible por accesibilidad y táctil); sin
precio tachado/ofertas (el inventario no tiene precio de lista); una sola imagen por producto (no hay galería múltiple).
**Pendiente adicional**: subir una foto propia por categoría desde el administrador (el campo existe; hoy se usa la
foto del producto); cajón lateral de carrito; filtros por precio.


---
## Tercera ronda — galería de fotos animada y pasarela de pagos (Wompi)

### 1. Varias fotos por producto
- **Administrador:** Catálogo online → botón de fotos en cada producto (con contador). Sube **varias a la vez**, ordénalas con
  un número y elimina las que no quieras. Máximo 8 adicionales por producto; 3 MB por foto; se validan (deben ser imágenes
  reales) y se reducen a 1600 px y se recomprimen. Una foto defectuosa no impide guardar las buenas.
- **Datos:** tabla nueva `TiendaProductoImagen` (por empresa + producto). La foto principal sigue siendo la del inventario
  (no se toca). Dos empresas que comparten un producto del catálogo global no ven las fotos de la otra.
- **Ficha pública:** galería con fundido entre fotos, miniaturas, flechas, contador, **zoom que sigue al mouse**, **deslizar
  con el dedo** en móvil, teclado (← →), y **vista ampliada** (`<dialog>`: Esc cierra, foco atrapado). Sin JavaScript se ve la
  primera foto.
- **Tarjetas:** la primera foto adicional aparece con fundido al pasar el mouse.
- **Animaciones:** aparición suave de bloques al hacer scroll, fundido en el carrusel de banners, "pop" del contador del
  carrito. Todo se desactiva con "reducir movimiento" del sistema. JS propio (`static/tienda/js/tienda.js`), sin librerías.

### 2. Pasarela de pagos con Wompi
Proveedor: **Wompi** (Bancolombia; tarjetas, PSE, Nequi, Bancolombia). Usa *Web Checkout*: el cliente paga en la página
segura de Wompi; **ningún dato de tarjeta pasa por este sistema**. Arquitectura abierta en `tienda/pagos/` para sumar otros
proveedores (ePayco, Mercado Pago…) sin tocar pedidos.

**Flujo**
1. Checkout: el cliente elige "Pagar ahora en línea" o "Pagar al recibir/transferencia" (según la configuración).
2. En línea: se crea el pedido **Pendiente de pago** con el stock **reservado** y un vencimiento (por defecto 30 min). Se arma
   la URL de Wompi con **firma de integridad**; el monto sale siempre del servidor.
3. Wompi notifica por **webhook firmado** (`/tienda/<slug>/pagos/wompi/eventos/`) y además, al volver el cliente, el sistema
   **confirma la transacción directamente con la API de Wompi** (no confía en la URL).
4. Aprobado → el pedido pasa solo a **Confirmado**. Rechazado → el cliente puede reintentar (máx. 5 intentos).
   Sin pago a tiempo → se **cancela y el stock vuelve** (al crear pedidos, al navegar la tienda, y con
   `python manage.py expirar_pedidos_sin_pago`).
5. Al entregar, la venta se registra con el método **"Pago en línea (Wompi)"**, que **no suma al efectivo de la caja**
   (se crea solo y no se puede cambiar por efectivo).

**Seguridad y robustez**
- Llaves por empresa, guardadas **cifradas** (Fernet) y **nunca mostradas** (campos de solo escritura; vacío = conservar).
- Webhook: firma verificada con el secreto de eventos de *esa* empresa; se exige que la firma cubra id, estado y monto;
  se busca la referencia solo dentro de la empresa; **monto y moneda deben coincidir** con el pedido; un pago aprobado nunca
  se degrada; eventos repetidos son idempotentes; bitácora (`PagoWebhook`). Tope de 64 KB. Sin CSRF (lo envía Wompi; la
  autenticidad la da la firma).
- Pago aprobado **después** de vencer: se reactiva el pedido si aún hay stock; si no, queda marcado para **reembolso**.
  Un segundo pago duplicado también deja aviso. Un pedido pagado que se cancela deja la nota "reembolsa desde Wompi".
- Un pedido de pago en línea no puede confirmarse a mano sin estar pagado (sí cancelarse) ni facturarse sin pago aprobado.

**Configuración (Tienda online → Pagos en línea, solo admin):** llave pública, secretos de integridad y de eventos (el
ambiente se deduce del prefijo `pub_test_` / `pub_prod_` y debe coincidir con los secretos), minutos para pagar, permitir
pago manual, botón **Probar conexión**, URL del webhook para copiar, últimos pagos y eventos recibidos.

**Migraciones:** `0003_galeria_productos`, `0004_pagos_en_linea` (solo aditivas; los pedidos existentes quedan "manual / no aplica").
**Dependencia:** `cryptography` agregada a `requirements.txt` (ya la usaba el módulo de 2FA pero faltaba).
**Variable recomendada:** `PAGOS_ENCRYPTION_KEY` (clave Fernet) en el `.env`; si falta se deriva de `SECRET_KEY`, y cambiar
`SECRET_KEY` haría ilegibles las llaves (el sistema lo detecta y pide reingresarlas).

### Pasos para salir a producción con Wompi
1. Crear la cuenta en Wompi y obtener las 4 llaves de **pruebas**. Guardarlas en *Pagos en línea* y pulsar *Probar conexión*.
2. En Wompi → Desarrolladores, pegar la **URL de eventos** que muestra la pantalla (debe ser **https pública**).
3. Hacer una compra de prueba (tarjetas de prueba de Wompi), una rechazada y una que venza. Revisar el pedido y "Eventos recibidos".
4. Programar `expirar_pedidos_sin_pago` cada 5 minutos (cron). Definir `PAGOS_ENCRYPTION_KEY`.
5. Cambiar a las llaves `pub_prod_…` / `prod_integrity_…` / `prod_events_…` y repetir con un pago real pequeño.
6. Si el servidor está detrás de un proxy, configurar `SECURE_PROXY_SSL_HEADER` para que la URL de retorno salga con https.

### Pruebas y verificación
- `python manage.py test tienda` → **140 OK** (27 previas + 113 nuevas). Cubren firma (con el vector de la documentación de
  Wompi), checkout, webhook (válido, firma falsa, monto distinto, duplicado, otra empresa, tienda cerrada), retorno,
  vencimientos, pagos tardíos, facturación y cifrado, además de la galería y el aislamiento entre empresas.
- Navegador real (Chromium, 29 comprobaciones): galería (miniaturas, flechas, teclado, deslizar, ampliar, zoom, fundido),
  segunda foto en tarjetas, "reducir movimiento", checkout y pedido pendiente, y pantallas de administración.
  Encontró un defecto que las pruebas de Django no veían (opciones de pago duplicadas en el checkout): corregido y con prueba.

### Límites (leer)
- **No se probó contra Wompi real** (el entorno no tiene salida a internet hacia Wompi). La firma de integridad coincide con el
  ejemplo oficial y la de eventos sigue su especificación, pero **debes hacer la prueba end-to-end en sandbox** (paso 3).
- Sin reembolsos automáticos: se hacen desde el panel de Wompi (el sistema deja el aviso).
- Solo COP. Un único proveedor activo por tienda.
- Los eventos solo llegan con una URL https pública; en local el pago se confirma al volver el cliente a la tienda.

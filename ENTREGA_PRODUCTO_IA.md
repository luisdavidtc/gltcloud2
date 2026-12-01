# Crear producto con IA · Fase 1

## Auditoría previa

Base de trabajo: rama `main` de `luisdavidtc/gltcloud2`, commit `e43e5e900fa5e6dc472e4459ae059261f01d4d40`. El ZIP de origen mencionado no estaba disponible en el entorno. La entrega contiene los archivos cambiados con sus rutas relativas a la raíz del proyecto.

| Punto revisado | Resultado y decisión |
| --- | --- |
| `inventory/views.py`, `ProductForm` y `product_form.html` | La creación valida los campos habituales, asigna la empresa, guarda el maestro, crea su disponibilidad y aplica stock, costo, precios y variantes. La edición tiene su propio flujo y registra movimientos si cambia el stock. El asistente renderiza el mismo formulario y su POST delega en `product_create`. |
| `Product.imagen` | Es un solo `ImageField` con `upload_to='productos/'`. Se mantiene su almacenamiento habitual. El formulario recibe la foto elegida al guardar como un archivo normal. Se puede reemplazar con el selector Imagen. |
| Galería de tienda online | `TiendaProductoImagen` guarda fotos adicionales por empresa y producto. La subida usa `request.FILES.getlist()` y Pillow para validar y optimizar. El inventario conserva sus originales en un borrador privado, pues aún no hay producto para asociar a la galería. |
| `purchases/views_facturas.py` y `purchases/facturas_ocr.py` | Compras usa la credencial de la empresa que resuelve `company.openai_config`, con respaldo en `OPENAI_API_KEY`, y llama a Responses con Bearer y `urllib`. El asistente reutiliza el resolvedor y aplica el mismo patrón de integración con visión y edición. |
| `sales/whatsapp.py` | Usa `urllib`, endpoints de Meta con host fijo, Bearer, timeout y tratamiento de errores HTTP. Ese patrón es aplicable al futuro adaptador de Instagram Graph API. |

## Uso de la Fase 1

1. En la lista de Inventario o en el formulario de producto, abre **Crear producto con IA**. El asistente requiere el módulo Inventario y el permiso `inventario.crear`.
2. Sube entre 1 y 5 imágenes JPEG, PNG o WebP, de hasta 8 MiB cada una, y añade contexto opcional sobre el producto. La subida usa JavaScript y bloques de hasta 2 MiB para ajustarse a los límites del alojamiento. El servidor valida el formato real, el peso y un máximo de 24 millones de píxeles. Los originales se conservan byte por byte en el borrador. Las copias enviadas se reducen a un lado máximo de 1280 px y se recodifican sin metadatos.
3. Revisa y edita el título, las descripciones y la categoría. El ERP compara la sugerencia de IA localmente con las categorías que admite el formulario normal de esa empresa. Si ninguna aplica, puede quedar vacía.
4. Elige una foto de referencia y el fondo. Genera la imagen cuadrada de **1080 × 1080** o la vertical de **1080 × 1350**. Se puede generar la segunda sin perder la primera, regenerar un formato o descargar cualquiera. El proveedor recibe la instrucción de editar exclusivamente el fondo. Una edición generativa puede alterar detalles. Compara con la foto original, en particular logos y texto, antes de utilizarla.
5. Selecciona la foto principal y continúa al formulario normal. La descripción corta y larga se combinan en el único campo de descripción de inventario. Completa código, precios, stock e impuestos. **El producto se crea al guardar el formulario normal.** Después de guardar, el borrador conserva las fotos originales y las imágenes generadas.

Las fotos del borrador se guardan en la base de datos para sobrevivir a los despliegues y se muestran mediante rutas autenticadas. Cada borrador se aísla por empresa y usuario. Las generaciones reciben únicamente las fotos de ese borrador y el contexto escrito. El catálogo de categorías se consulta localmente. El ERP no adjunta precios, costos ni registros de clientes.

La cuota se renueva por mes calendario según la zona horaria de Django. El análisis y cada generación o regeneración reservan una operación. Un intento que llega al proveedor cuenta aunque falle. Los reintentos internos frente a errores transitorios son parte de la misma operación. El registro guarda empresa, usuario, tipo, fecha y estado. En PostgreSQL la reserva se serializa con un bloqueo por empresa.

## Instalación

1. Extrae el ZIP en la raíz de GLT Cloud e instala las dependencias existentes en `requirements.txt`.
2. Ejecuta `python manage.py migrate inventory` contra la base del entorno antes de publicar el código. En Vercel, usa la conexión PostgreSQL de ese entorno con SSL. El script de despliegue de la base consultada no incluye Inventario explícitamente.
3. Configura la clave en **Configuración → Inteligencia artificial** para la empresa o define `OPENAI_API_KEY` en el servidor. Si la clave proviene de esa pantalla, se usa el servicio de descifrado existente.
4. Comprueba el almacenamiento de `Product.imagen` en el entorno de destino antes de guardar productos con foto. La vista previa, los originales y las descargas de IA funcionan desde la base de datos. El guardado final utiliza el almacenamiento habitual de Inventario, que debe ser escribible y persistente. En el Vercel actual el proyecto define almacenamiento local y solo publica `MEDIA_URL` desde Django con `DEBUG`. Para persistir y servir la foto principal allí hace falta configurar almacenamiento persistente para los medios del ERP.

| Variable opcional | Valor predeterminado |
| --- | --- |
| `PRODUCTO_IA_PROVEEDOR` | `openai` |
| `PRODUCTO_IA_MODELO_TEXTO` | `gpt-4o-mini`, modelo con visión y salida estructurada |
| `PRODUCTO_IA_MODELO_IMAGEN` | `gpt-image-2.5-sunburst`, modelo de edición de imágenes. El valor anterior `gpt-image-1` se convierte automáticamente al modelo vigente |
| `PRODUCTO_IA_CUOTA_MENSUAL` | `30` operaciones por empresa, o `0` para bloquear llamadas |
| `PRODUCTO_IA_CUOTAS_EMPRESA` | `{}`. Para asignar 60 operaciones a la empresa 12, usa `{"12":60}`. |

## Archivos

- `inventory/ia/` agrega los modelos, la validación de fotos, el adaptador de OpenAI, la revisión, las descargas y el paso al formulario habitual.
- `inventory/models.py` registra los nuevos modelos de la app. `inventory/migrations/0023_producto_ia.py` crea solo las tablas de borradores, fotos y uso, más sus índices y restricción.
- `inventory/urls.py` registra las rutas nuevas. Se mantiene el código de las vistas normales de alta, edición, importación y Kardex.
- `templates/inventory/` agrega las pantallas y el botón. `static/js/producto-ia-subir.js` gestiona la subida por bloques.
- `inventory/tests_producto_ia.py` prueba el flujo con un proveedor simulado. `.env.example` documenta la configuración.

## Instagram · requisito previo a la Fase 2

El almacenamiento local actual no ofrece una URL pública HTTPS persistente para las imágenes que Meta debe leer. Se propone un bucket **S3 compatible** con CDN HTTPS, separado del borrador privado, y acceso de escritura limitado a las imágenes que se decida publicar. Cloudinary es otra opción. Para S3, las variables propuestas son `PRODUCTO_IA_MEDIA_ENDPOINT`, `PRODUCTO_IA_MEDIA_BUCKET`, `PRODUCTO_IA_MEDIA_REGION`, `PRODUCTO_IA_MEDIA_ACCESS_KEY`, `PRODUCTO_IA_MEDIA_SECRET_KEY` y `PRODUCTO_IA_MEDIA_PUBLIC_BASE_URL`. Son variables de diseño para la siguiente fase y todavía no las lee el código.

La Fase 2 podrá cifrar el token y los IDs por empresa con Fernet, guardar auditoría por usuario y producto, crear el contenedor de Meta y publicar cuando esté listo. Hasta entonces la pantalla muestra **Descargar imagen**.

## Validación

```sh
python manage.py check
python manage.py makemigrations inventory --check --dry-run
python manage.py test inventory.tests_producto_ia inventory.tests_variantes inventory.tests_kardex
node --check static/js/producto-ia-subir.js
```

Las pruebas simulan OpenAI y no hacen llamadas reales. La validación del aspecto de una imagen generada por un proveedor real y el despliegue en Vercel quedan pendientes.

### Resultados ejecutados

- `manage.py check` terminó sin observaciones y `makemigrations inventory --check --dry-run` confirmó que la migración cubre los modelos.
- Pasaron las 7 pruebas nuevas. De 41 pruebas en el conjunto de Inventario IA, variantes y Kardex pasaron 40. La prueba existente `VistasKardexTests.test_permisos` espera 403 y recibe 302 para el vendedor. Se reprodujo el mismo resultado sobre el commit base limpio.
- `node --check` aprobó el script de subida.

# Asistente GLT del Dashboard

## Diagnóstico

La rama base tenía indicadores del Dashboard y la integración OpenAI compartida por inventario, voz POS y OCR. No se encontró el widget de chat, su endpoint, su historial ni funcionalidad de adjuntos para ese chat. La configuración de IA ya resolvía la credencial por empresa o entorno. El Dashboard ya reservaba la utilidad al dueño efectivo del local.

El asistente toma la empresa activa del contexto autenticado. No acepta empresa ni SQL del navegador o de OpenAI. Usa coincidencias locales y, cuando hace falta, pide al cliente OpenAI existente que seleccione una consulta o guía por identificador. Las opciones del modelo contienen títulos y la pregunta del usuario con una redacción básica de identificadores, correos y URL. Los resultados y nombres del negocio se renderizan con texto plano desde el servidor. No se mandan al proveedor.

## Consultas disponibles

Todas las consultas son de lectura. Los códigos y títulos viven en el catálogo del servidor.

| Consulta | Módulo y permiso | Alcance |
|---|---|---|
| Ventas del día y del mes | Ventas, `ventas.ver` y dueño | Ventas completadas del local |
| Mis ventas de hoy | Ventas y `ventas.crear` | Ventas completadas del usuario en el local |
| Ganancia del mes | Ventas, `ventas.ver` y dueño | Ganancia registrada de ventas completadas del local |
| Productos por agotarse | Inventario y `inventario.ver` | Existencia local igual o menor al mínimo |
| Mesas abiertas | Gastronomía, `gastronomia.panel` y salón activo | Cuentas abiertas o con cuenta solicitada en mesas del local |
| Platos más vendidos en siete días | Gastronomía, `ventas.ver` y dueño | Tres platos asociados al menú local por unidades vendidas |
| Cartera por cobrar | Créditos, `creditos.reportes`, dueño y programa Mayorista | Saldos de créditos activos del local |
| Equipos en reparación y órdenes por entregar | Reparaciones, `servicio.ver` y programa Servicio técnico | Conteos de órdenes por los estados vigentes del ERP |

Las guías de anulación, creación de productos, apertura de mesa y creación de órdenes viven en el JSON de ayuda y verifican módulo, permiso y programa cuando aplica. El dueño puede consultar cómo retomar su asistente pendiente. Las solicitudes fuera del catálogo reciben un mensaje de ayuda.

## Datos y control

El historial de la interfaz presenta las consultas recientes del usuario y local durante 30 días, con hasta 50 preguntas visibles. La auditoría almacena usuario, empresa, fecha, pregunta, consulta y resultado de autorización. Al recargar, se restauran las preguntas recientes. Los resultados de negocio no se guardan. Nueva conversación oculta la sesión anterior y Borrar historial limpia el texto, conservando contadores y registros de autorización. Los 30 días delimitan la consulta de historial; la purga física de registros no se automatizó.

Los límites predeterminados son 15 por usuario y hora, 60 por usuario y día, 120 por empresa y hora y 500 por empresa y día. Se pueden personalizar con el ajuste Django `GLT_ASISTENTE_LIMITES` en ese orden. El máximo de pregunta es de 400 caracteres. Las respuestas son plantillas breves de servidor. La selección de OpenAI puede usar `GLT_ASISTENTE_MODELO` y usa el tiempo de espera de seis segundos por intento del adaptador existente. Superadmin puede desactivar el asistente y ver las consultas registradas de los últimos 30 días en la ficha de empresa.

## Instalar y probar

Aplicar `python manage.py migrate tenants` para instalar la migración aditiva `0017_asistente_glt`. Publicar los estáticos con el proceso habitual. El retroceso a `0016_pago_manual` retira los campos y el historial de esta función. La clave permanece en la configuración OpenAI existente del servidor.

1. Entrar al Dashboard como dueño y abrir el botón de chat. Consultar ventas y cambiar de empresa para comprobar el alcance local.
2. Entrar como vendedor o cajero con permisos de ventas. Consultar ventas propias y pedir ganancia o costos. Comprobar que recibe el rechazo y que las sugerencias respetan su perfil.
3. Probar con una empresa de cada programa y con el módulo correspondiente activado. Desactivarlo y revisar que su consulta deje de aparecer.
4. Probar una guía verificada y una pregunta ajena a la base. Simular un fallo del proveedor en un entorno de prueba y comprobar el reintento.
5. Probar el interruptor de tema, el ancho móvil, Tab y Escape. Confirmar la visibilidad del botón de cerrar, los anuncios de respuesta y el retorno del foco al disparador.
6. Borrar el historial y desactivar el asistente desde Superadmin. Recargar el Dashboard y comprobar que ya no aparece.

Quedaron fuera los adjuntos, acciones de escritura, food cost, consumo de ingredientes, pedidos para llevar y Domicilios, ventas por lista, cupos agotados y carga de técnicos. Tampoco se verificó una llamada real a OpenAI ni el recorrido con navegador móvil o lector de pantalla.

## Archivos completos

- `dashboard/asistente.py`
- `dashboard/asistente_catalogo.py`
- `dashboard/ayuda/asistente_glt.json`
- `dashboard/test_asistente_glt.py`
- `dashboard/urls.py`
- `dashboard/views.py`
- `docs/ASISTENTE-GLT.md`
- `platform_admin/urls.py`
- `platform_admin/views.py`
- `static/css/asistente-glt.css`
- `static/js/asistente-glt.js`
- `templates/dashboard/asistente_glt.html`
- `templates/dashboard/index.html`
- `templates/platform_admin/empresa_detail.html`
- `tenants/models.py`
- `tenants/migrations/0017_asistente_glt.py`

El paquete excluye los cambios locales anteriores del paso 6 y del panel de Gastronomía.

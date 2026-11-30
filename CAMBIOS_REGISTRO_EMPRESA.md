# Registro público de empresas en GLT Cloud

Base del ZIP: `luisdavidtc/gltcloud2`, rama `main`, commit `44f581379b959a0eec9ede28b47c00ef1d10e11d`. El ZIP de origen mencionado no estaba disponible en el espacio de trabajo. Los archivos de esta entrega mantienen las rutas relativas a la raíz del repositorio.

## Altas y verificación

- **Autoregistro.** El botón «Registrar empresa» del login abre `/registro/`. Se piden los datos comerciales, los del dueño, una contraseña con confirmación, al menos un motivo y ambas aceptaciones. Los validadores de Django comprueban la contraseña. El usuario nuevo tiene rol `ADMIN` y `es_dueno=True`.
- **Superadmin.** Se mantienen los formularios, el plan opcional, la confirmación cuando no hay módulos habilitables y la contraseña temporal que se muestra una sola vez y debe cambiarse al ingresar. Al elegir un plan, el alta aplica la lista blanca a sus módulos. Los demás períodos de plan siguen usando la duración configurada para el plan seleccionado.
- **Servicio compartido.** Empresa, dueño, módulos, suscripción, consentimiento y auditoría se guardan en una transacción según el origen. El registro público valida NIT, correo y usuario sin distinguir mayúsculas. La respuesta visible ante un duplicado es la misma que ante un alta recibida.
- **Pendiente.** Se reutiliza `Empresa.Estado.SUSPENDIDA` y el dueño queda con `is_active=False`. La solicitud de registro distingue la espera de verificación y guarda motivos, detalles y fecha de verificación. El enlace firmado contiene un identificador aleatorio y vence en 48 horas. Abrirlo muestra un formulario. Enviar la contraseña elegida completa el alta sin iniciar sesión y evita que un lector automático de correo la active. El enlace se usa una sola vez tras la verificación.
- **Envío.** El correo sale después del commit. Si el enlace venció o falló el envío, el dueño puede repetir el formulario con el mismo NIT, correo, usuario y contraseña para solicitar otro enlace mientras siga pendiente.
- **Control de intentos.** Cinco envíos de alta y cinco verificaciones por IP en cada ventana de 15 minutos, con contadores compartidos en la base de datos. El campo invisible absorbe envíos automáticos simples. En Vercel se usa `X-Vercel-Forwarded-For` cuando la plataforma lo aporta. En otros entornos se usa `REMOTE_ADDR`.
- **Auditoría.** `RegistroAuditoria.valor_nuevo.origen` indica `autoregistro` o `superadmin`. Los consentimientos se guardan en dos filas con usuario, empresa, IP y versión del documento si se configuró.

## Prueba y módulos

El alta pública genera una suscripción `PRUEBA` con el plan `prueba` y exactamente 30 días desde el alta. El contador empieza al crear la empresa. La verificación habilita el acceso con la suscripción que ya se creó. Al vencer, se aplica el mismo control de licencia del ERP.

La lista de opciones es `ventas`, `reparaciones` y `contabilidad`. **Ventas** añade tres dependencias:

| Módulo | Por qué se habilita con Ventas |
| --- | --- |
| `caja` | El POS exige una sesión abierta para registrar la venta y las vistas de caja exigen el módulo. |
| `inventario` | Permite crear y administrar los productos y existencias que usa el POS para vender. |
| `clientes` | El POS consume el modal de clientes, cuya vista exige este módulo. |

Sin Ventas se activan solo las opciones elegidas. Si se habilita únicamente Reparaciones, la búsqueda propia de ese módulo puede usar clientes ya disponibles, mientras que el modal compartido de Clientes conserva su permiso existente. La misma lista blanca, con las dependencias de Ventas, limita los módulos por defecto del plan en el alta manual. `gestion_municipal` y los demás módulos fuera de la lista quedan excluidos de las dos altas incluso si están asociados al plan. El catálogo, el menú y las operaciones posteriores de administración siguen teniendo su flujo habitual.

## Archivos

| Archivo | Cambio |
| --- | --- |
| `tenants/services.py` | Servicio atómico compartido, lista blanca, suscripciones y auditoría. |
| `tenants/registro_forms.py`, `tenants/registro_views.py`, `tenants/registro_urls.py` | Formulario, alta, enlace firmado y verificación. |
| `tenants/models.py` | Dos modelos nuevos para la solicitud y los contadores. |
| `tenants/migrations/0007_registro_empresa.py` | Crea las dos tablas. |
| `tenants/migrations/0008_catalogo_registro_empresa.py` | Garantiza que existan las seis entradas de catálogo y que `prueba` tenga duración 30. No crea filas de `EmpresaModulo` ni cambia suscripciones anteriores. |
| `platform_admin/views.py` | Alta manual mediante el servicio. |
| `erp_config/urls.py`, `tenants/middleware.py`, `accounts/middleware.py` | Ruta pública y exenciones para redirigir a usuarios ya autenticados. |
| `templates/accounts/login.html`, `templates/accounts/registro_empresa.html`, `templates/accounts/_registro_campo.html` | Botón y pantallas nuevas con los estilos del login. |
| `tenants/tests_registro_empresa.py` | Pruebas de altas, módulos, verificación, duplicados, vencimiento y reversión ante fallo. |

## Instalación y prueba

1. Extrae el ZIP en la raíz del repositorio. Instala las dependencias de `requirements.txt`.
2. Aplica `python manage.py migrate tenants` con la conexión al entorno que corresponda. El script de compilación actual de Vercel ejecuta migraciones por aplicación y no incluye `tenants`. En producción aplica esta migración a PostgreSQL antes de habilitar el código nuevo, con la configuración SSL del proyecto.
3. Configura las variables SMTP existentes en el entorno que deba entregar los correos: `EMAIL_HOST`, `EMAIL_PORT`, `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD`, `DEFAULT_FROM_EMAIL` y TLS según el proveedor. Configura `USE_HTTPS=True` detrás del proxy de Vercel y usa el dominio público autorizado del ERP al registrarte. En desarrollo, el backend de consola imprime el enlace.
4. En producción configura `REGISTRO_TERMINOS_URL` y `REGISTRO_TRATAMIENTO_URL` con las URL de tus documentos vigentes. La base consultada no incluye esos documentos para el registro SaaS. Para identificar la versión aceptada, configura `REGISTRO_TERMINOS_VERSION` y `REGISTRO_TRATAMIENTO_VERSION`.
5. Abre el login en una ventana privada y registra una empresa nueva. Comprueba que el login falla antes de verificar, abre el enlace, confirma la contraseña y prueba iniciar sesión por correo y por usuario. En el panel de Superadmin verifica módulos y fechas, y prueba un alta manual con plan y otra sin plan.

Comandos de validación:

```bash
python manage.py check
python manage.py makemigrations tenants --check --dry-run
python manage.py test tenants.tests_registro_empresa accounts.tests_login_password platform_admin.tests_mensajes tenants.tests tenants.tests_sucursales tenants.tests_sucursales_e2e
```

### Resultados

- `manage.py check` terminó sin observaciones y `makemigrations tenants --check --dry-run` confirmó que el esquema está cubierto por las migraciones incluidas.
- Pasaron las 11 pruebas nuevas. Las pruebas usan SQLite y el backend de correo en memoria. La entrega SMTP queda por comprobar en el entorno desplegado.
- En la corrida ampliada pasaron 80 pruebas existentes. Otras dos fallaron también al ejecutarlas sobre el commit base limpio: el detalle de un cliente de otra empresa devuelve 302 donde la prueba espera 403 o 404, y el selector de una sola empresa sigue mostrando la acción de cambio de empresa.
- La ejecución global sin etiquetas quedó bloqueada al descubrir los scripts aislados de la raíz que sustituyen módulos de Django en `sys.modules`. Los archivos de esa suite se conservaron.

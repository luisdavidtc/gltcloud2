# Acceso con Google en GLT Cloud

## Antes de aprobar

Esta rama usa las sesiones de Django y el registro de empresas existentes. No incluye migraciones. Render solo ejecutará migraciones pendientes si hay un comando que invoque `manage.py migrate` en Build, Pre-Deploy, Start o en los scripts llamados desde esos pasos. Revisar los comandos del servicio en Settings y comprobar `python manage.py migrate --plan` antes de desplegar. Si aparecen cambios pendientes, probarlos en una copia aislada antes de aplicarlos.

### Copia de PostgreSQL

En el servicio PostgreSQL de Render, abrir Recovery y generar y descargar una exportación si el plan lo permite. Como alternativa, usar las credenciales externas de Connect desde una IP autorizada con los clientes PostgreSQL de la misma versión principal que el servidor. Sustituir HOST, PUERTO, USUARIO y BASE. El comando solicita la contraseña de forma interactiva.

```sh
umask 077
PGSSLMODE=require pg_dump -h HOST -p PUERTO -U USUARIO -W -Fc -f glt-pre-google.dump BASE
pg_restore --list glt-pre-google.dump
```

Guardar el archivo cifrado fuera del repositorio. Para ensayar la recuperación, crear una base local vacía y restaurar allí. Verificar previamente que la conexión apunta a una instancia de pruebas y comprobar las tablas y conteos después de restaurar.

```sh
createdb -h localhost glt_ensayo
pg_restore -h localhost --exit-on-error --no-owner --no-privileges -d glt_ensayo glt-pre-google.dump
```

## Google Cloud

1. En Google Cloud Console, crear o seleccionar el proyecto y abrir Google Auth Platform.
2. En Branding configurar GLT Cloud, soporte, contacto, página principal https://gltcloud.filtrosafar.com y los enlaces públicos de privacidad y términos. Verificar filtrosafar.com si Google lo pide.
3. En Audience elegir External y añadir usuarios de prueba durante las pruebas. En Data Access limitar los permisos a openid, email y profile.
4. En Clients crear un cliente OAuth de tipo Web application. Registrar como URI de redirección autorizada la dirección exacta del dominio principal, incluida la barra final.

   `https://gltcloud.filtrosafar.com/cuentas/google/callback/`

   Solo si se usa el dominio alternativo como dominio de inicio, autorizar también `https://gltcloud.onrender.com/cuentas/google/callback/`. Para desarrollo, preferir un cliente independiente con `http://127.0.0.1:8000/cuentas/google/callback/` y DEBUG local. El flujo de servidor no requiere orígenes JavaScript.

5. Guardar el ID y el secreto en el gestor seguro de Render. Tras validar con cuentas de prueba, pasar la audiencia a producción y completar las verificaciones solicitadas por Google.

## Render

En el servicio web, abrir Environment y añadir estas variables sin guardar secretos en Git.

| Nombre | Valor |
| --- | --- |
| GOOGLE_CLIENT_ID | ID del cliente web |
| GOOGLE_CLIENT_SECRET | Secreto del mismo cliente |
| GOOGLE_REDIRECT_URI | https://gltcloud.filtrosafar.com/cuentas/google/callback/ |

Comprobar también `USE_HTTPS=True` detrás del proxy HTTPS de Render, `DEBUG=False`, una SECRET_KEY estable y privada, ALLOWED_HOSTS y CSRF_TRUSTED_ORIGINS para el dominio público. Conservar las entradas actuales. Confirmar que la configuración de correo envía códigos reales. Las cuentas existentes de correo externo sin Gmail ni Workspace necesitan confirmar un código adicional. La prueba de licencia y los módulos siguen el registro normal.

El botón aparece solo en el origen exacto configurado para conservar la sesión de autorización. Usar https://gltcloud.filtrosafar.com/cuentas/login/ y dirigir el tráfico del dominio alternativo al dominio principal si procede. Comprobar que el servicio instala requirements.txt y publica los archivos estáticos. Mantener producción en su rama actual hasta la aprobación.

## Verificación y reversión

En una instancia de pruebas con base aislada, verificar el ingreso por contraseña, la cancelación en Google, una cuenta existente, el selector, el bloqueo de usuarios y empresas suspendidos, el rechazo del superadministrador y una empresa nueva. Abandonar el formulario y confirmar que no aparecen registros empresariales. El formulario caduca en 15 minutos. Para desactivar Google, retirar las tres variables y reiniciar el servicio. Esto conserva el acceso por contraseña y los datos de las empresas.

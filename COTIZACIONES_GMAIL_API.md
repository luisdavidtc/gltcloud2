# Enviar cotizaciones por Gmail API en Vercel

El ERP puede enviar PDF de cotizaciones por HTTPS desde el Gmail autorizado. El destinatario se toma del correo guardado en el cliente. Solo cambia el transporte de cotizaciones cuando se selecciona `gmail_api`.

## Autorizar la cuenta remitente

1. En [Google Cloud Console](https://console.cloud.google.com/), crea o selecciona un proyecto y habilita **Gmail API**.
2. En **Google Auth Platform**, configura la pantalla de consentimiento. Para una cuenta personal de Gmail el público es externo. Mientras el proyecto esté en modo de prueba, agrega `info.gltcloud@gmail.com` como usuario de prueba. Los tokens de proyectos externos en pruebas caducan a los siete días. Para un uso estable, revisa el estado de publicación y los requisitos de consentimiento de Google.
3. Crea un cliente OAuth tipo **Aplicación web**. En **URI de redireccionamiento autorizados** agrega exactamente `https://developers.google.com/oauthplayground`.
4. Abre [OAuth 2.0 Playground](https://developers.google.com/oauthplayground/). En el engranaje selecciona **Use your own OAuth credentials** y pega el Client ID y el Client Secret. Elige acceso Offline si aparece la opción.
5. En el primer paso, escribe el alcance `https://www.googleapis.com/auth/gmail.send` y pulsa **Authorize APIs**. Inicia sesión como `info.gltcloud@gmail.com`. Luego pulsa **Exchange authorization code for tokens** y guarda el **Refresh token**.

## Variables de Vercel

En **gltcloud2 → Settings → Environment Variables**, configura las cinco variables en **Production**.

| Variable | Valor |
| --- | --- |
| `COTIZACIONES_CORREO_TRANSPORTE` | `gmail_api` |
| `COTIZACIONES_FROM_EMAIL` | `info.gltcloud@gmail.com` |
| `COTIZACIONES_GMAIL_CLIENT_ID` | ID del cliente OAuth |
| `COTIZACIONES_GMAIL_CLIENT_SECRET` | Secreto del cliente OAuth |
| `COTIZACIONES_GMAIL_REFRESH_TOKEN` | Refresh token del paso anterior |

Aplica un despliegue de producción después de guardar las variables. Abre una cotización existente y pulsa **Enviar por correo**. Comprueba **Enviados** en el Gmail autorizado y revisa el destinatario. Evita publicar, pegar en el chat o guardar en Git las credenciales.

[Referencia de Gmail API](https://developers.google.com/workspace/gmail/api/reference/rest/v1/users.messages/send) · [Vigencia de las credenciales OAuth](https://developers.google.com/identity/protocols/oauth2#expiration)

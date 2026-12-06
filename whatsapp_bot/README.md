# Bot de WhatsApp de GLT Cloud

El bot atiende un número comercial y una empresa por despliegue. Usa una lista interactiva y permite escribir consultas. Lee precios, existencias y estados de servicio del ERP. Los precios de reparación se publican por código de producto, con una lista explícita por modelo y servicio. La consulta de productos usa el catálogo público existente. El estado de una orden se entrega solo si el número remitente coincide con el teléfono o celular registrado para esa orden.

## Configuración de producción

| Variable | Valor |
|---|---|
| `WHATSAPP_CLOUD_PHONE_ID` | ID del número remitente, ya usado por la integración de avisos. |
| `WHATSAPP_CLOUD_TOKEN` | Token de producción con permiso de mensajería para ese número. |
| `WHATSAPP_BOT_META_APP_SECRET` | Secreto de la app de Meta, disponible en Configuración de la app. |
| `WHATSAPP_BOT_VERIFY_TOKEN` | Secreto aleatorio que se escribe también en el campo de verificación del webhook de Meta. |
| `WHATSAPP_BOT_EMPRESA_ID` | ID de la empresa o sucursal que atenderá el bot. |
| `WHATSAPP_BOT_REDIS_URL`, `WHATSAPP_BOT_REDIS_TOKEN` | URL y token REST de una base Redis de Upstash. |
| `WHATSAPP_BOT_OPENAI_MODEL` | Opcional. Usa `gpt-4o-mini` por defecto. |
| `WHATSAPP_BOT_ADVISOR_PHONE` | Número de un asesor. Usa uno distinto del número del bot. |
| `WHATSAPP_BOT_REPAIR_CATALOG` | JSON que vincula modelo y servicio al código de cada tarifa publicable. |

El bot reutiliza la llave de OpenAI de Configuración → Integraciones → Inteligencia artificial, con `OPENAI_API_KEY` como respaldo. La IA clasifica texto y conserva el contexto de la consulta. Los textos de respuesta y las decisiones de acceso se determinan en el servidor. Guarda las credenciales como secretos del despliegue.

Ejemplo de catálogo con códigos ficticios. Usa códigos reales de la empresa. Si la tarifa incluye instalación, el producto que representa esa tarifa debe tener el precio final registrado en el ERP.

```json
{
  "iphone 15 pro max|pantalla": {
    "Original": "PANT-15PM-ORIG",
    "GX OLED": "PANT-15PM-GX",
    "Genérica": "PANT-15PM-GEN"
  }
}
```

Una vez desplegado y configurado, en Meta abre «Configurar webhooks» y usa la URL HTTPS del ERP con la ruta `/integraciones/whatsapp/webhook/`. Pega el token de verificación, guarda y suscribe el campo `messages` de la cuenta de WhatsApp. Prueba desde otro celular enviando «Menú» y luego una consulta de reparación. Para comprobar la consulta privada, utiliza una orden de prueba registrada para el número que escribe.

Redis guarda el contexto estructurado durante una hora y el identificador derivado de mensajes procesados durante siete días. La derivación usa el secreto de la app y separa las claves por empresa. Los avisos salientes de caja y tesorería mantienen su configuración independiente. El enlace a un asesor se abre desde el chat del cliente.

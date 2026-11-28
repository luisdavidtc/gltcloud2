# Portal Ciudadano — FASE 1 (estructura demostrativa)

## Decisión de arquitectura
El ERP es Django con plantillas y ya publica una zona pública sin login (`/tienda/`). Se creó una **app Django
independiente** (`portal_ciudadano`) dentro del mismo repositorio: plantillas, CSS (`static/portal/`) y URLs
propias, **sin extender `base.html` del ERP** ni usar su sesión. Un frontend separado (React/Next) habría añadido
Node y un segundo despliegue sin necesidad hoy. Como `urls.py` es autónomo, a futuro puede servirse como URLconf
de un host propio (`portalciudadano.<dominio>`, solo referencia; no registrado ni publicado) o extraerse a otro servicio.

## Estado
35 páginas navegables bajo `/portal/` (inicio, acceso, área ciudadana, catastro, tributos, pagos, trámites,
institucional). Contenido en `contenido.py`. **Todo es demostración:**
* Sin autenticación ciudadana, sin cuentas, sin almacenamiento. Los formularios no tienen `action` ni atributos `name`
  (aunque se envíen no viaja nada, tampoco contraseñas).
* El flujo de pago es una simulación: no hay pasarela/banco, no se cobra, no se marca nada como pagado, sin comprobantes válidos.
* Activación: `PORTAL_CIUDADANO_HABILITADO` (verdadera por defecto solo con `DEBUG=True`; si no, 404).

## Contrato de API previsto (no implementado)
`/api/portal/v1/` con token ciudadano, resolviendo la alcaldía por host/slug:
`auth/registro|login|recuperar`, `perfil`, `inmuebles`, `inmuebles/{id}`, `obligaciones`, `estado-cuenta`, `pagos`
(iniciar/confirmar por webhook), `solicitudes`, `reclamos`, `notificaciones`, `tramites` (catálogo público),
`citas`, `noticias`, `transparencia/documentos`.
Reglas: cada ciudadano solo accede a sus datos (filtro por ciudadano **y** por alcaldía en servidor);
los pagos confirmados se reflejan en Recaudación → Tesorería → Contabilidad mediante eventos internos;
este módulo no duplica lógica de negocio: solo consume la API. `views.py` pasaría de leer `contenido.py` a un cliente de la API.

## Pendiente
Registro/login ciudadano real (modelo aparte del `CustomUser` del ERP), API, multi-alcaldía por dominio,
pasarelas y bancos, comprobantes, notificaciones reales, accesibilidad (WCAG) y pruebas.

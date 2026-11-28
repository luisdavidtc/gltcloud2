# Domicilios GLT — Fase 1: cobertura y arranque

## Cambios
- **Cobertura validada en servidor** (`tienda/domicilios_geo.py`, `domicilios_services.validar_entrega`): Colombia → polígono de la zona → centro y radio → distancia máxima desde el local. Antes se aceptaban coordenadas de cualquier lugar (incluido 0,0).
- **Zonas** con `geometria` (GeoJSON simplificado), `latitud`, `longitud` y `radio_km`. Si el punto sale del barrio se prueba la zona de la ciudad.
- **Lista de verificación** en el panel; el módulo no se puede activar sin local con ubicación, zona activa, domiciliario activo y envío habilitado en la tienda.
- **Mapas**: solo OpenStreetMap. Se eliminó la opción Google (el formulario ya la forzaba a OSM). Leaflet 1.9.4 se sirve desde `static/vendor/leaflet` (sin unpkg).
- **Checkout**: mapa con marcador arrastrable y «Usar mi ubicación»; sin campos de latitud/longitud; sugerencias de barrio por ciudad; el mapa aparece tras las notas y el barrio junto a la ciudad.
- **Panel**: radio de distancia máxima dibujado alrededor del local; zonas por clic (centro + radio) o por límites; botón «Quitar límites y radio»; ids de formularios sin duplicados.

## Migración
`tienda/migrations/0009_domicilios_cobertura.py` (aditiva): campos nuevos, restricción `radio_km > 0` y normalización de `mapa` a `osm`. Probada sobre una copia de tu `db.sqlite3`.

## Archivos
Nuevos: `tienda/domicilios_geo.py`, `tienda/migrations/0009_domicilios_cobertura.py`, `tienda/tests_domicilios_fase1.py`, `static/vendor/leaflet/**`.
Modificados: `tienda/domicilios_models.py`, `domicilios_services.py`, `domicilios_views.py`, `tienda/forms.py`, `templates/tienda/domicilios/panel.html`, `templates/tienda/publica/checkout.html`, `static/js/domicilios_glt.js`, `static/js/domicilios_config_mapa.js`, `INSTALACION-Domicilios-GLT.md`.

## Pasos
1. Copia los archivos respetando las rutas.
2. `python manage.py migrate` y `python manage.py collectstatic --noinput`.
3. En el panel: marca el local, crea zonas, crea un domiciliario y activa el módulo.

## Pruebas
`python manage.py test tienda.tests_domicilios_fase1 tienda.tests_domicilios_glt --settings=erp_config.settings_domicilios_pruebas` (24 pruebas). Además se probó en Chromium el checkout (clic, arrastre, envío, error por ubicación fuera de Colombia) y el panel (zona por centro y radio, guardado y restauración al editar).

## Pendiente conocido (ajeno a esta fase)
`tienda.tests_temas` tiene 2 fallos que ya existían en el código original (`302 != 403` en permisos de tema).

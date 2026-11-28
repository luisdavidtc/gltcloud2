document.querySelectorAll('[data-ubicacion]').forEach(boton => {
    const form = boton.closest('form');
    const aviso = form.querySelector('[data-ubicacion-aviso]');
    boton.addEventListener('click', () => {
        if (!navigator.geolocation) {
            aviso.textContent = 'Tu navegador no permite obtener la ubicación. Márcala en el mapa.';
            return;
        }
        aviso.textContent = 'Obteniendo ubicación…';
        boton.disabled = true;
        navigator.geolocation.getCurrentPosition(({coords}) => {
            document.getElementById(boton.dataset.latitud).value = coords.latitude.toFixed(6);
            document.getElementById(boton.dataset.longitud).value = coords.longitude.toFixed(6);
            document.getElementById(boton.dataset.longitud).dispatchEvent(new Event('input', {bubbles: true}));
            aviso.textContent = 'Ubicación registrada. Si no es exacta, arrastra el marcador.';
            boton.disabled = false;
        }, () => {
            aviso.textContent = 'No pudimos obtener tu ubicación. Autoriza el acceso o márcala en el mapa.';
            boton.disabled = false;
        }, {timeout: 10000, maximumAge: 0, enableHighAccuracy: true});
    });
});

const ciudad = document.querySelector('[data-ciudad-domicilio]');
const tipo = document.getElementById('id_tipo_entrega');
const contenedorMapa = document.querySelector('[data-mapa-entrega]');
const reglasDomicilio = document.getElementById('reglasDomicilio');
if (ciudad && tipo && reglasDomicilio) {
    const reglas = JSON.parse(reglasDomicilio.textContent);
    const barrios = document.getElementById('barriosDomicilio');
    const actualizar = () => {
        const anterior = tipo.value;
        for (const opcion of tipo.options) {
            if (opcion.value === 'recogida') opcion.disabled = ciudad.value !== reglas.recogida;
            if (opcion.value === 'envio') opcion.disabled = !reglas.envio.includes(ciudad.value);
        }
        const elegida = [...tipo.options].find(opcion => opcion.value === anterior);
        if (elegida?.disabled || !elegida?.value) {
            tipo.value = [...tipo.options].find(opcion => opcion.value && !opcion.disabled)?.value || '';
        }
        if (barrios) {
            barrios.replaceChildren(...(reglas.barrios?.[ciudad.value] || []).map(barrio => new Option(barrio, barrio)));
        }
        if (contenedorMapa) {
            contenedorMapa.hidden = tipo.value !== 'envio';
            if (!contenedorMapa.hidden) document.dispatchEvent(new Event('mapa-entrega-visible'));
        }
    };
    ciudad.addEventListener('change', actualizar);
    tipo.addEventListener('change', actualizar);
    actualizar();
}

if (contenedorMapa) {
    const latitud = document.getElementById('id_latitud_entrega');
    const longitud = document.getElementById('id_longitud_entrega');
    const aviso = contenedorMapa.querySelector('[data-ubicacion-aviso]');
    if (!window.L) {
        aviso.textContent = 'No se pudo cargar el mapa. Usa el botón «Usar mi ubicación».';
    } else {
        const centroLat = parseFloat(contenedorMapa.dataset.centroLat);
        const centroLon = parseFloat(contenedorMapa.dataset.centroLon);
        const hayCentro = Number.isFinite(centroLat) && Number.isFinite(centroLon);
        const lienzo = L.map('mapaEntregaLienzo', {scrollWheelZoom: false})
            .setView(hayCentro ? [centroLat, centroLon] : [4.6, -74.1], hayCentro ? 13 : 6);
        L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
            maxZoom: 19,
            referrerPolicy: 'strict-origin-when-cross-origin',
            attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
        }).addTo(lienzo);
        let marcador;
        const normalizarLongitud = valor => ((valor + 180) % 360 + 360) % 360 - 180;
        function escribir(punto) {
            latitud.value = Math.max(-90, Math.min(90, punto.lat)).toFixed(6);
            longitud.value = normalizarLongitud(punto.lng).toFixed(6);
        }
        function fijar(punto, acercar) {
            const posicion = [punto.lat, normalizarLongitud(punto.lng)];
            if (!marcador) {
                marcador = L.marker(posicion, {draggable: true}).addTo(lienzo);
                marcador.on('dragend', () => {
                    escribir(marcador.getLatLng());
                    aviso.textContent = 'Ubicación ajustada.';
                });
            } else {
                marcador.setLatLng(posicion);
            }
            if (acercar) lienzo.setView(posicion, Math.max(lienzo.getZoom(), 17));
        }
        function leerCampos() {
            const lat = parseFloat(latitud.value);
            const lon = parseFloat(longitud.value);
            if (Number.isFinite(lat) && Number.isFinite(lon) && Math.abs(lat) <= 90 && Math.abs(lon) <= 180) {
                fijar({lat, lng: lon}, true);
            }
        }
        lienzo.on('click', evento => {
            escribir(evento.latlng);
            fijar(evento.latlng, false);
            aviso.textContent = 'Ubicación marcada. Puedes arrastrar el marcador para ajustarla.';
        });
        longitud.addEventListener('input', evento => { if (!evento.isTrusted) leerCampos(); });
        document.addEventListener('mapa-entrega-visible', () => {
            lienzo.invalidateSize();
            if (marcador) lienzo.setView(marcador.getLatLng(), Math.max(lienzo.getZoom(), 17));
        });
        leerCampos();
        setTimeout(() => lienzo.invalidateSize(), 0);
    }
}

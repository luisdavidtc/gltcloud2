document.addEventListener('DOMContentLoaded', () => {
    const form = document.getElementById('configDomicilios');
    if (!form) return;
    const ciudad = form.elements.ciudad;
    const direccion = form.elements.direccion;
    const mapa = document.getElementById('mapaLocal');
    const aviso = mapa.querySelector('[data-mapa-aviso]');
    const enlace = mapa.querySelector('[data-mapa-enlace]');
    const latitud = form.elements.latitud;
    const longitud = form.elements.longitud;
    if (!window.L) {
        aviso.textContent = 'No se pudo cargar el mapa. Verifica la conexión a Internet y recarga la página.';
        return;
    }
    const lienzo = L.map('mapaLocalLienzo').setView([4.6, -74.1], 6);
    L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
        maxZoom: 19,
        referrerPolicy: 'strict-origin-when-cross-origin',
        attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
    }).addTo(lienzo);
    let marcador;
    let version = 0;
    let temporizador;
    let buscando = false;
    let circuloMaximo;
    const radioMaximo = form.elements.radio_maximo_km;
    function dibujarRadioMaximo() {
        if (circuloMaximo) { lienzo.removeLayer(circuloMaximo); circuloMaximo = null; }
        const km = parseFloat(radioMaximo && radioMaximo.value);
        if (!marcador || !Number.isFinite(km) || km <= 0) return;
        circuloMaximo = L.circle(marcador.getLatLng(), {
            radius: km * 1000, color: '#0d6efd', weight: 1, dashArray: '6 6', fillOpacity: .04, interactive: false,
        }).addTo(lienzo);
    }
    if (radioMaximo) radioMaximo.addEventListener('input', dibujarRadioMaximo);
    function colocar(punto, guardar = true) {
        const lat = Math.max(-90, Math.min(90, punto.lat));
        const lon = ((punto.lng + 180) % 360 + 360) % 360 - 180;
        if (guardar) {
            latitud.value = lat.toFixed(6);
            longitud.value = lon.toFixed(6);
        }
        if (!marcador) {
            marcador = L.marker([lat, lon], {draggable: true}).addTo(lienzo);
            marcador.on('dragend', () => colocarManual(marcador.getLatLng()));
        } else marcador.setLatLng([lat, lon]);
        enlace.hidden = false;
        enlace.href = 'https://www.openstreetmap.org/?' + new URLSearchParams({mlat:lat,mlon:lon}) + '#map=18/' + lat + '/' + lon;
        aviso.textContent = 'Ubicación seleccionada. Guarda la configuración para conservarla.';
        dibujarRadioMaximo();
    }
    lienzo.on('click', evento => colocarManual(evento.latlng));
    if (latitud.value && longitud.value) {
        colocar({lat: Number(latitud.value), lng: Number(longitud.value)}, false);
        lienzo.setView(marcador.getLatLng(), 17);
    }
    mapa.querySelector('[data-mapa-gps]').addEventListener('click', () => {
        if (!navigator.geolocation) return;
        const actual = version;
        navigator.geolocation.getCurrentPosition(posicion => {
            if (actual !== version) return;
            colocarManual({lat: posicion.coords.latitude, lng: posicion.coords.longitude});
            lienzo.setView(marcador.getLatLng(), 17);
        }, () => { aviso.textContent = 'Autoriza la ubicación o selecciona el punto haciendo clic en el mapa.'; },
        {enableHighAccuracy: true, timeout: 10000});
    });
    const terminos = {
        'avenida carrera':'AK','avenida calle':'AC','carrera':'CR','calle':'CL',
        'avenida':'AV','transversal':'TV','diagonal':'DG','circular':'CQ',
        'autopista':'AUT','carretera':'CT','kilometro':'KM','kilómetro':'KM',
        'apartamento':'AP','interior':'IN','bloque':'BL','torre':'TO',
        'piso':'PI','local':'LC','oficina':'OF','manzana':'MZ','lote':'LT',
        'casa':'CA','barrio':'BR','urbanizacion':'UR','urbanización':'UR',
        'conjunto':'CONJ','edificio':'ED','vereda':'VDA',
    };
    const patron = new RegExp('(^|[^a-záéíóúñ])(' +
        Object.keys(terminos).join('|').replaceAll(' ', '\\s+') +
        ')(?=$|[^a-záéíóúñ])', 'gi');
    function normalizar() {
        direccion.value = direccion.value.replace(patron, (_, inicio, termino) =>
            inicio + terminos[termino.toLocaleLowerCase('es').replace(/\s+/g, ' ')])
            .replaceAll('#', ' ').replace(/\s+/g, ' ').trim();
    }
    function actualizar() {
        if (marcador) {
            const etiqueta = document.createElement('span');
            etiqueta.textContent = direccion.value + ', ' + ciudad.value;
            marcador.bindTooltip(etiqueta);
        }
    }
    const resultados = document.createElement('select');
    resultados.className = 'form-select mt-2';
    resultados.setAttribute('aria-label', 'Dirección encontrada');
    resultados.hidden = true;
    mapa.appendChild(resultados);
    function cancelarBusqueda() {
        ++version;
        clearTimeout(temporizador);
        buscando = false;
        resultados.hidden = true;
    }
    function colocarManual(punto) {
        cancelarBusqueda();
        colocar(punto);
        actualizar();
    }
    async function buscarDireccion(actual) {
        normalizar();
        aviso.textContent = 'Buscando la dirección…';
        resultados.hidden = true;
        try {
            const respuesta = await fetch(mapa.dataset.busquedaUrl + '?' + new URLSearchParams({
                ciudad:ciudad.value, texto:direccion.value,
            }));
            const datos = await respuesta.json();
            if (actual !== version) return;
            if (!respuesta.ok) throw new Error(datos.error);
            resultados.replaceChildren(new Option('Selecciona la dirección encontrada', ''));
            datos.opciones.forEach((opcion, indice) => resultados.add(new Option(opcion.nombre, String(indice))));
            resultados.hidden = datos.opciones.length < 2;
            const elegir = indice => {
                if (actual !== version) return;
                const punto = datos.opciones[indice];
                resultados.value = String(indice);
                colocar({lat:punto.lat,lng:punto.lon});
                lienzo.setView(marcador.getLatLng(),17);
                actualizar();
                aviso.textContent = 'Ubicación marcada automáticamente. Verifica el punto y guarda la configuración.';
            };
            resultados.onchange = () => { if (resultados.value !== '') elegir(Number(resultados.value)); };
            if (datos.opciones.length) elegir(0);
            else aviso.textContent = 'No se encontró esa dirección. Revisa la ciudad y la dirección o marca la entrada del local en el mapa.';
        } catch (error) {
            if (actual === version) aviso.textContent = (error.message || 'No se pudo localizar la dirección.') +
                ' Puedes marcar la entrada del local haciendo clic en el mapa.';
        } finally {
            if (actual === version) buscando = false;
        }
    }
    function programarBusqueda() {
        cancelarBusqueda();
        latitud.value = longitud.value = '';
        if (marcador) {
            lienzo.removeLayer(marcador);
            marcador = null;
        }
        dibujarRadioMaximo();
        enlace.hidden = true;
        buscando = Boolean(direccion.value.trim() && ciudad.value.trim());
        if (!buscando) {
            aviso.textContent = 'Completa la ciudad y la dirección para ubicar el local.';
            return;
        }
        aviso.textContent = 'Buscando la dirección…';
        const actual = version;
        temporizador = setTimeout(() => buscarDireccion(actual), 700);
    }
    direccion.addEventListener('input', programarBusqueda);
    ciudad.addEventListener('change', programarBusqueda);
    form.addEventListener('submit', evento => {
        if (buscando) {
            evento.preventDefault();
            aviso.textContent = 'Espera a que termine la búsqueda antes de guardar.';
            return;
        }
        normalizar();
    });
    actualizar();

    const zonaForm = document.getElementById('zonaCoberturaForm');
    if (!zonaForm) return;
    const zonaMapa = L.map('mapaCobertura').setView([4.6,-74.1],6);
    L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
        maxZoom:19, referrerPolicy:'strict-origin-when-cross-origin',
        attribution:'&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
    }).addTo(zonaMapa);
    const zonaAviso = document.getElementById('zonaCoberturaAviso');
    const zonaResultado = document.getElementById('zonaCoberturaResultado');
    const zLat = zonaForm.elements.latitud;
    const zLon = zonaForm.elements.longitud;
    const zRadio = zonaForm.elements.radio_km;
    const zGeometria = zonaForm.elements.geometria;
    let capa;
    let circulo;
    let centroZona;
    let consultaZona = 0;
    function quitarCapas() {
        if (capa) { zonaMapa.removeLayer(capa); capa = null; }
        if (circulo) { zonaMapa.removeLayer(circulo); circulo = null; }
        if (centroZona) { zonaMapa.removeLayer(centroZona); centroZona = null; }
    }
    function dibujarCirculo(ajustar) {
        if (circulo) { zonaMapa.removeLayer(circulo); circulo = null; }
        const lat = parseFloat(zLat.value);
        const lon = parseFloat(zLon.value);
        if (!Number.isFinite(lat) || !Number.isFinite(lon)) return;
        if (!centroZona) {
            centroZona = L.marker([lat, lon], {draggable: true}).addTo(zonaMapa);
            centroZona.on('dragend', () => fijarCentro(centroZona.getLatLng(), false));
        } else centroZona.setLatLng([lat, lon]);
        const km = parseFloat(zRadio.value);
        if (Number.isFinite(km) && km > 0) {
            circulo = L.circle([lat, lon], {
                radius: km * 1000, color: '#dc3545', fillColor: '#dc3545', weight: 2, fillOpacity: .2, interactive: false,
            }).addTo(zonaMapa);
            if (ajustar) zonaMapa.fitBounds(circulo.getBounds(), {padding: [15, 15]});
        } else if (ajustar) zonaMapa.setView([lat, lon], 14);
    }
    function fijarCentro(punto, ajustar) {
        zGeometria.value = '';
        if (capa) { zonaMapa.removeLayer(capa); capa = null; }
        zLat.value = Math.max(-90, Math.min(90, punto.lat)).toFixed(6);
        zLon.value = (((punto.lng + 180) % 360 + 360) % 360 - 180).toFixed(6);
        if (!zRadio.value) zRadio.value = '2';
        dibujarCirculo(ajustar);
        zonaAviso.textContent = 'Centro marcado. Ajusta el radio en kilómetros o arrastra el marcador.';
    }
    function pintarLimites(geometria, ajustar) {
        quitarCapas();
        capa = L.geoJSON(geometria, {
            style: {color: '#dc3545', fillColor: '#dc3545', weight: 2, fillOpacity: .25}, interactive: false,
        }).addTo(zonaMapa);
        if (ajustar) zonaMapa.fitBounds(capa.getBounds(), {padding: [15, 15], maxZoom: 16});
    }
    zonaMapa.on('click', evento => fijarCentro(evento.latlng, false));
    zRadio.addEventListener('input', () => dibujarCirculo(false));
    const limpiar = document.getElementById('zonaLimpiar');
    if (limpiar) limpiar.addEventListener('click', () => {
        quitarCapas();
        zGeometria.value = '';
        zLat.value = zLon.value = zRadio.value = '';
        zonaResultado.hidden = true;
        zonaAviso.textContent = 'Sin límites propios: se usará la distancia máxima desde el local.';
    });
    async function buscarZona() {
        const actual = ++consultaZona;
        zonaResultado.hidden = true;
        if (!zonaForm.elements.ciudad.value.trim()) return;
        zonaAviso.textContent = 'Buscando límites de cobertura…';
        try {
            const respuesta = await fetch(mapa.dataset.busquedaUrl + '?' + new URLSearchParams({
                ciudad:zonaForm.elements.ciudad.value, texto:zonaForm.elements.barrio.value, zona:'1',
            }));
            const datos = await respuesta.json();
            if (actual !== consultaZona) return;
            if (!respuesta.ok) throw new Error(datos.error);
            zonaResultado.replaceChildren(new Option('Selecciona la zona encontrada',''));
            datos.opciones.forEach((opcion,indice) => zonaResultado.add(new Option(opcion.nombre,String(indice))));
            const elegir = indice => {
                pintarLimites(datos.opciones[indice].geometria, true);
                zGeometria.value = JSON.stringify(datos.opciones[indice].geometria);
                zLat.value = zLon.value = zRadio.value = '';
                zonaAviso.textContent = 'Cobertura: ' + datos.opciones[indice].nombre;
            };
            zonaResultado.onchange = () => { if(zonaResultado.value !== '') elegir(Number(zonaResultado.value)); };
            zonaResultado.hidden = datos.opciones.length < 2;
            if (datos.opciones.length === 1) elegir(0);
            else zonaAviso.textContent = datos.opciones.length ? 'Selecciona la localidad o barrio correcto.' : 'El servicio no tiene límites publicados para esta zona.';
        } catch(error) {
            if(actual === consultaZona) zonaAviso.textContent = (error.message || 'No se pudo consultar la cobertura.') +
                ' Puedes marcar el centro de la zona en el mapa y definir un radio.';
        }
    }
    zonaForm.elements.barrio.addEventListener('change',buscarZona);
    zonaForm.elements.ciudad.addEventListener('change',buscarZona);
    if (zGeometria.value) {
        try {
            pintarLimites(JSON.parse(zGeometria.value), true);
            zonaAviso.textContent = 'Zona con límites guardados.';
        } catch (error) { zGeometria.value = ''; }
    } else if (zLat.value && zLon.value) {
        dibujarCirculo(true);
        zonaAviso.textContent = 'Zona con centro y radio guardados.';
    } else if (zonaForm.elements.ciudad.value) buscarZona();
});

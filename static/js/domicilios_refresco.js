(function () {
    'use strict';
    var CLAVE = 'glt-domicilios-sonido';
    var contexto = null;
    var titulo = document.title;
    var parpadeando = false;

    function sonidoActivo() {
        try { return localStorage.getItem(CLAVE) === '1'; } catch (e) { return false; }
    }
    function guardarSonido(valor) {
        try { localStorage.setItem(CLAVE, valor ? '1' : '0'); } catch (e) { /* sin almacenamiento */ }
    }
    function audio() {
        var Contexto = window.AudioContext || window.webkitAudioContext;
        if (!contexto && Contexto) contexto = new Contexto();
        if (contexto && contexto.state === 'suspended') contexto.resume();
        return contexto;
    }
    function pitar() {
        var ctx = audio();
        if (!ctx || ctx.state !== 'running') return false;
        [0, 0.22, 0.44].forEach(function (retraso, i) {
            var oscilador = ctx.createOscillator();
            var ganancia = ctx.createGain();
            var inicio = ctx.currentTime + retraso;
            oscilador.type = 'sine';
            oscilador.frequency.value = i === 2 ? 1046 : 880;
            ganancia.gain.setValueAtTime(0.0001, inicio);
            ganancia.gain.exponentialRampToValueAtTime(0.3, inicio + 0.02);
            ganancia.gain.exponentialRampToValueAtTime(0.0001, inicio + 0.18);
            oscilador.connect(ganancia);
            ganancia.connect(ctx.destination);
            oscilador.start(inicio);
            oscilador.stop(inicio + 0.2);
        });
        return true;
    }
    function etiquetarBotones() {
        var activo = sonidoActivo();
        document.querySelectorAll('[data-sonido]').forEach(function (boton) {
            boton.setAttribute('aria-pressed', activo ? 'true' : 'false');
            boton.textContent = activo ? 'Sonido de avisos activado' : 'Activar sonido de avisos';
        });
    }
    function anunciar(texto) {
        var region = document.getElementById('refrescoAnuncio');
        if (!region) {
            region = document.createElement('div');
            region.id = 'refrescoAnuncio';
            region.className = 'visually-hidden';
            region.setAttribute('role', 'status');
            region.setAttribute('aria-live', 'polite');
            document.body.appendChild(region);
        }
        region.textContent = '';
        window.setTimeout(function () { region.textContent = texto; }, 50);
    }
    function llamarLaAtencion(zona) {
        if (sonidoActivo()) pitar();
        if (navigator.vibrate) navigator.vibrate([200, 100, 200]);
        if (document.hidden && !parpadeando) {
            parpadeando = true;
            document.title = '● ' + (zona.dataset.titulo || 'Nuevo aviso');
        }
    }

    document.addEventListener('click', function (evento) {
        var boton = evento.target.closest('[data-sonido]');
        if (!boton) return;
        var activar = !sonidoActivo();
        guardarSonido(activar);
        if (activar) { audio(); pitar(); }
        etiquetarBotones();
    });
    // Los navegadores solo permiten sonido tras una interacción: si el sonido ya estaba activo, se desbloquea al primer toque.
    document.addEventListener('pointerdown', function () { if (sonidoActivo()) audio(); }, { once: true });
    document.addEventListener('visibilitychange', function () {
        if (!document.hidden && parpadeando) { parpadeando = false; document.title = titulo; }
    });
    etiquetarBotones();

    var zona = document.querySelector('[data-refrescar]');
    if (!zona) return;
    var intervalo = Math.max(10, parseInt(zona.dataset.intervalo || '20', 10)) * 1000;
    var modo = zona.dataset.modo || 'reemplazar';
    var url = zona.dataset.url || window.location.href;
    var ocupado = false;
    var temporizador = null;

    function detener() {
        if (temporizador) { window.clearInterval(temporizador); temporizador = null; }
    }
    function mostrarAviso(nueva) {
        zona.dataset.firma = nueva.dataset.firma;
        zona.textContent = '';
        var caja = document.createElement('div');
        caja.className = 'alert alert-warning d-flex flex-wrap justify-content-between align-items-center gap-2';
        caja.setAttribute('role', 'alert');
        var texto = document.createElement('span');
        texto.textContent = zona.dataset.mensaje || 'Hay cambios.';
        var boton = document.createElement('button');
        boton.type = 'button';
        boton.className = 'btn btn-sm btn-warning';
        boton.textContent = 'Actualizar';
        boton.addEventListener('click', function () { window.location.reload(); });
        caja.appendChild(texto);
        caja.appendChild(boton);
        zona.appendChild(caja);
    }
    function aplicar(nueva) {
        var antes = zona.dataset.total;
        var ahora = nueva.dataset.total;
        var hayAviso = zona.dataset.silencio === undefined &&
            (antes === undefined || ahora === undefined || parseInt(ahora, 10) > parseInt(antes, 10));
        var mensaje = zona.dataset.mensaje || 'Hay cambios.';
        if (modo === 'aviso') {
            mostrarAviso(nueva);
            detener();
        } else {
            zona.replaceWith(nueva);
            zona = nueva;
            etiquetarBotones();
            var estado = document.querySelector('[data-estado-pedido]');
            if (estado && zona.dataset.estado) estado.textContent = zona.dataset.estado;
            if (zona.hasAttribute('data-finalizado')) detener();
        }
        if (hayAviso) { llamarLaAtencion(zona); anunciar(mensaje); }
    }
    function consultar() {
        if (document.hidden || ocupado) return;
        ocupado = true;
        fetch(url, { headers: { 'X-Requested-With': 'refresco' }, credentials: 'same-origin', cache: 'no-store' })
            .then(function (respuesta) { return respuesta.ok ? respuesta.text() : null; })
            .then(function (html) {
                if (!html) return;
                var nueva = new DOMParser().parseFromString(html, 'text/html').querySelector('[data-refrescar]');
                if (nueva && nueva.dataset.firma !== zona.dataset.firma) aplicar(nueva);
            })
            .catch(function () { /* sin conexión: se reintenta en el siguiente ciclo */ })
            .then(function () { ocupado = false; });
    }

    if (zona.hasAttribute('data-finalizado')) return;
    temporizador = window.setInterval(consultar, intervalo);
    document.addEventListener('visibilitychange', function () { if (!document.hidden) consultar(); });
})();

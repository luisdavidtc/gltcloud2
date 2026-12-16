(() => {
    const raiz = document.querySelector('[data-glt-chat]');
    if (!raiz) return;
    const panel = raiz.querySelector('.glt-chat-panel');
    const abrir = raiz.querySelector('.glt-chat-launch');
    const mensajes = raiz.querySelector('.glt-chat-mensajes');
    const sugerencias = raiz.querySelector('.glt-chat-sugerencias');
    const form = raiz.querySelector('form');
    const pregunta = form.elements.pregunta;
    const espera = raiz.querySelector('.glt-chat-espera');
    const error = raiz.querySelector('.glt-chat-error');
    const reintentar = error.querySelector('button');
    let cargado = false;
    let ocupado = false;
    let ultimaPregunta = '';

    function agregar(texto, propia = false, fecha = new Date(), detalles = {}) {
        const articulo = document.createElement('article');
        articulo.className = 'glt-chat-mensaje';
        if (propia) articulo.dataset.propio = '';
        const parrafo = document.createElement('p');
        parrafo.textContent = texto;
        articulo.append(parrafo);
        if (detalles.valor) {
            const valor = document.createElement('strong');
            valor.className = 'glt-chat-valor';
            valor.textContent = detalles.valor;
            articulo.append(valor);
        }
        if (detalles.filas?.length) {
            const lista = document.createElement('ul');
            lista.className = 'glt-chat-resultados';
            detalles.filas.forEach(fila => {
                const elemento = document.createElement('li');
                const valor = document.createElement('strong');
                valor.textContent = fila.valor;
                elemento.append(document.createTextNode(fila.nombre), valor);
                lista.append(elemento);
            });
            articulo.append(lista);
        }
        if (detalles.pasos?.length) {
            const lista = document.createElement('ol');
            detalles.pasos.forEach(paso => {
                const li = document.createElement('li');
                li.textContent = paso;
                lista.append(li);
            });
            articulo.append(lista);
        }
        if (detalles.url?.startsWith('/') && !detalles.url.startsWith('//')) {
            const enlace = document.createElement('a');
            enlace.href = detalles.url;
            enlace.textContent = 'Abrir en GLT Cloud';
            articulo.append(enlace);
        }
        const hora = document.createElement('time');
        hora.dateTime = fecha.toISOString();
        hora.textContent = fecha.toLocaleTimeString('es-CO', {timeZone: 'America/Bogota', hour: '2-digit', minute: '2-digit'});
        articulo.append(hora);
        mensajes.append(articulo);
        mensajes.scrollTop = mensajes.scrollHeight;
    }

    function bienvenida() {
        agregar('Hola. Puedo ayudarte a consultar tu negocio y a usar GLT Cloud.');
    }

    async function consultar(datos) {
        const respuesta = await fetch(raiz.dataset.url, {
            method: datos ? 'POST' : 'GET', body: datos, cache: 'no-store',
            signal: AbortSignal.timeout(16000), headers: {'Accept': 'application/json'},
        });
        if (respuesta.redirected) throw new Error();
        return {respuesta, datos: await respuesta.json()};
    }

    function aviso(texto, permiteReintento) {
        error.querySelector('span').textContent = texto;
        reintentar.hidden = !permiteReintento;
        error.hidden = false;
    }

    async function cargar() {
        if (cargado || ocupado) return;
        ocupado = true;
        try {
            const {respuesta, datos} = await consultar();
            if (!respuesta.ok) {
                aviso(datos.texto, false);
                return;
            }
            bienvenida();
            datos.historial.forEach(fila => agregar(fila.pregunta, true, new Date(fila.creado)));
            datos.sugerencias.forEach(texto => {
                const boton = document.createElement('button');
                boton.type = 'button';
                boton.textContent = texto;
                boton.addEventListener('click', () => enviar(texto, true));
                sugerencias.append(boton);
            });
            cargado = true;
        } catch {
            aviso('No pude conectarme. Intenta de nuevo.', true);
        } finally {
            ocupado = false;
        }
    }

    async function enviar(texto, mostrar) {
        if (ocupado || !texto) return;
        ocupado = true;
        ultimaPregunta = texto;
        if (mostrar) agregar(texto, true);
        pregunta.value = '';
        error.hidden = true;
        espera.hidden = false;
        form.querySelector('button').disabled = true;
        try {
            const cuerpo = new FormData(form);
            cuerpo.set('pregunta', texto);
            const {respuesta, datos} = await consultar(cuerpo);
            if (!respuesta.ok) {
                aviso(datos.texto || 'No pude conectarme. Intenta de nuevo.', respuesta.status >= 500);
                return;
            }
            agregar(datos.texto, false, new Date(), datos);
            ultimaPregunta = '';
        } catch {
            aviso('No pude conectarme. Intenta de nuevo.', true);
        } finally {
            ocupado = false;
            espera.hidden = true;
            form.querySelector('button').disabled = false;
            if (!panel.hidden) pregunta.focus();
        }
    }

    function mostrarPanel(mostrar) {
        panel.hidden = !mostrar;
        abrir.setAttribute('aria-expanded', String(mostrar));
        if (mostrar) {
            cargar();
            pregunta.focus();
        } else abrir.focus();
    }

    abrir.addEventListener('click', () => mostrarPanel(panel.hidden));
    raiz.querySelector('[data-cerrar]').addEventListener('click', () => mostrarPanel(false));
    raiz.querySelector('[data-minimizar]').addEventListener('click', () => mostrarPanel(false));
    panel.addEventListener('keydown', evento => {
        if (evento.key === 'Escape') mostrarPanel(false);
    });
    form.addEventListener('submit', evento => {
        evento.preventDefault();
        enviar(pregunta.value.trim(), true);
    });
    reintentar.addEventListener('click', () => {
        error.hidden = true;
        if (ultimaPregunta) enviar(ultimaPregunta, false);
        else cargar();
    });
    async function reiniciar(accion) {
        if (ocupado || (accion === 'borrar' && !window.confirm('¿Borrar el historial del asistente en este local?'))) return;
        ocupado = true;
        try {
            const cuerpo = new FormData(form);
            cuerpo.delete('pregunta');
            cuerpo.set('accion', accion);
            const {respuesta} = await consultar(cuerpo);
            if (!respuesta.ok) throw new Error();
            mensajes.replaceChildren();
            bienvenida();
            error.hidden = true;
            ultimaPregunta = '';
            pregunta.focus();
        } catch {
            aviso('No pude actualizar el historial. Intenta de nuevo.', false);
        } finally {
            ocupado = false;
        }
    }
    raiz.querySelector('[data-nueva]').addEventListener('click', () => reiniciar('nueva'));
    raiz.querySelector('[data-borrar]').addEventListener('click', () => reiniciar('borrar'));
})();

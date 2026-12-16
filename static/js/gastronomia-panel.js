(() => {
    const panel = document.getElementById('gastro-en-vivo');
    if (!panel) return;

    const estado = document.getElementById('gastro-conexion');
    let actualizado = performance.now();
    let conectado = true;
    let solicitando = false;

    function duracion(segundos) {
        const minutos = String(Math.floor(segundos / 60)).padStart(2, '0');
        return minutos + ':' + String(segundos % 60).padStart(2, '0');
    }

    function pintar() {
        const marca = panel.querySelector('[data-actualizado]');
        const tiempo = Math.floor((performance.now() - actualizado) / 1000);
        const reloj = Date.parse(marca.dataset.actualizado) + tiempo * 1000;
        for (const contador of panel.querySelectorAll('[data-cronometro]')) {
            const segundos = Math.max(0, Math.floor((reloj - Date.parse(contador.dataset.cronometro)) / 1000));
            const nivel = segundos >= 1200 ? 'Urgente' : segundos >= 600 ? 'Atención' : 'Normal';
            contador.textContent = duracion(segundos);
            contador.classList.toggle('text-danger', nivel === 'Urgente');
            contador.classList.toggle('text-warning-emphasis', nivel === 'Atención');
            contador.setAttribute('aria-label', nivel + ', ' + Math.floor(segundos / 60) + ' minutos');
        }
        for (const contador of panel.querySelectorAll('[data-duracion]')) {
            contador.textContent = duracion(Math.max(0, Number(contador.dataset.duracion)));
        }
        if (conectado) estado.textContent = 'En vivo · actualizado hace ' + tiempo + ' s';
    }

    async function actualizar() {
        if (document.hidden || solicitando || panel.contains(document.activeElement)) return;
        solicitando = true;
        try {
            const respuesta = await fetch(panel.dataset.url, {
                cache: 'no-store', signal: AbortSignal.timeout(8000),
            });
            if (!respuesta.ok || respuesta.redirected) throw new Error('Sin datos');
            const plantilla = document.createElement('template');
            plantilla.innerHTML = await respuesta.text();
            if (!plantilla.content.querySelector('[data-actualizado]')) throw new Error('Sin datos');
            if (panel.contains(document.activeElement)) return;
            panel.replaceChildren(plantilla.content);
            actualizado = performance.now();
            conectado = true;
            estado.classList.remove('text-danger');
            estado.removeAttribute('role');
            pintar();
        } catch {
            conectado = false;
            estado.classList.add('text-danger');
            estado.setAttribute('role', 'alert');
            estado.textContent = 'Sin conexión con el panel. Mostrando los últimos datos recibidos.';
        } finally {
            solicitando = false;
        }
    }

    pintar();
    setInterval(pintar, 1000);
    setInterval(actualizar, 12000);
    document.addEventListener('visibilitychange', actualizar);
    window.addEventListener('online', actualizar);
})();

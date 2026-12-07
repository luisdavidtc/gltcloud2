(() => {
    const panel = document.getElementById('origen-lista-favoritos');
    const abrir = document.querySelector('[data-origen-favoritos]');
    if (!panel || !abrir) return;

    const clave = 'glt:favoritos:' + panel.dataset.tienda;
    const lista = panel.querySelector('[data-origen-lista]');
    const vacio = panel.querySelector('[data-origen-vacio]');
    let favoritos = new Map();
    try {
        const guardados = JSON.parse(localStorage.getItem(clave) || '[]');
        favoritos = new Map(guardados.filter(item => (
            Array.isArray(item) && typeof item[0] === 'string'
            && item[0].startsWith('/tienda/' + panel.dataset.tienda + '/')
            && typeof item[1] === 'string'
        )).slice(0, 100));
    } catch {
        // Los favoritos quedan disponibles en memoria si el navegador restringe su almacenamiento.
    }

    const controles = [];
    function actualizar() {
        vacio.hidden = favoritos.size > 0;
        lista.replaceChildren();
        for (const [url, nombre] of favoritos) {
            const fila = document.createElement('li');
            const enlace = document.createElement('a');
            enlace.href = url;
            enlace.textContent = nombre;
            const quitar = document.createElement('button');
            quitar.type = 'button';
            quitar.className = 'btn btn-sm btn-link';
            quitar.textContent = 'Quitar';
            quitar.setAttribute('aria-label', 'Quitar de favoritos: ' + nombre);
            quitar.addEventListener('click', () => alternar(url, nombre));
            fila.append(enlace, quitar);
            lista.append(fila);
        }
        for (const {boton, url} of controles) {
            const activo = favoritos.has(url);
            boton.setAttribute('aria-pressed', String(activo));
            boton.firstElementChild.className = activo ? 'bi bi-heart-fill' : 'bi bi-heart';
        }
    }

    function alternar(url, nombre) {
        if (!favoritos.delete(url)) {
            if (favoritos.size >= 100) favoritos.delete(favoritos.keys().next().value);
            favoritos.set(url, nombre);
        }
        try { localStorage.setItem(clave, JSON.stringify([...favoritos])); } catch {}
        actualizar();
    }

    for (const tarjeta of document.querySelectorAll('.tv-card')) {
        const enlace = tarjeta.querySelector('.tv-card__titulo a');
        const url = enlace?.getAttribute('href');
        if (!url?.startsWith('/tienda/' + panel.dataset.tienda + '/')) continue;
        const nombre = enlace.textContent.trim();
        const boton = document.createElement('button');
        boton.type = 'button';
        boton.className = 'origen-corazon';
        boton.setAttribute('aria-label', 'Favorito: ' + nombre);
        const icono = document.createElement('i');
        icono.setAttribute('aria-hidden', 'true');
        boton.append(icono);
        boton.addEventListener('click', () => alternar(url, nombre));
        tarjeta.append(boton);
        controles.push({boton, url});
    }
    abrir.hidden = false;
    abrir.addEventListener('click', () => {
        panel.hidden = !panel.hidden;
        abrir.setAttribute('aria-expanded', String(!panel.hidden));
    });
    actualizar();
})();

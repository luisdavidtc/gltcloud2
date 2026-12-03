(() => {
    if (window.self !== window.top) return;
    const barra = document.getElementById('posPestanas');
    const contenido = document.querySelector('.erp-content');
    const principal = document.querySelector('.erp-main');
    if (!barra || !contenido || !principal) return;

    const lista = barra.querySelector('[data-lista]');
    const pestañas = new Map();
    const opciones = Array.from(barra.querySelectorAll('[data-modulo]'));
    let activa;

    function ubicar() {
        const borde = contenido.getBoundingClientRect();
        const cabecera = contenido.querySelector('.erp-navbar');
        document.body.style.setProperty('--pos-pestanas-izquierda', Math.max(0, borde.left) + 'px');
        document.body.style.setProperty('--pos-pestanas-arriba', Math.max(0, cabecera?.getBoundingClientRect().bottom || 0) + 'px');
        document.body.style.setProperty('--pos-pestanas-abajo', barra.offsetHeight + 'px');
    }

    function elegir(pestaña) {
        activa = pestaña;
        principal.inert = !pestaña || Boolean(pestaña.marco);
        principal.style.visibility = pestaña ? '' : 'hidden';
        for (const abierta of pestañas.values()) {
            const seleccionada = abierta === pestaña;
            abierta.elemento.classList.toggle('activa', seleccionada);
            abierta.boton.setAttribute('aria-pressed', String(seleccionada));
            if (abierta.marco) abierta.marco.hidden = !seleccionada;
        }
        pestaña?.boton.scrollIntoView({block: 'nearest', inline: 'nearest'});
        ubicar();
    }

    function cerrar(pestaña) {
        if (pestaña.editada && !window.confirm('¿Cerrar esta pestaña y descartar los cambios sin guardar?')) return;
        pestañas.delete(pestaña.clave);
        pestaña.elemento.remove();
        pestaña.marco?.remove();
        if (activa === pestaña) elegir(pestañas.values().next().value);
        (activa?.boton || barra.querySelector('.pos-pestanas-mas')).focus();
    }

    function abrir(opcion) {
        const clave = opcion.dataset.modulo;
        if (pestañas.has(clave)) {
            elegir(pestañas.get(clave));
            return;
        }
        const nombre = opcion.textContent.trim();
        const elemento = document.createElement('div');
        elemento.className = 'pos-pestana';
        const boton = document.createElement('button');
        boton.type = 'button';
        const icono = document.createElement('i');
        icono.className = 'bi ' + opcion.dataset.icono;
        icono.setAttribute('aria-hidden', 'true');
        boton.append(icono, nombre);
        const botonCerrar = document.createElement('button');
        botonCerrar.type = 'button';
        botonCerrar.setAttribute('aria-label', 'Cerrar ' + nombre);
        botonCerrar.textContent = '×';
        elemento.append(boton, botonCerrar);
        lista.append(elemento);

        const pestaña = {clave, elemento, boton};
        if (opcion.dataset.url) {
            const marco = document.createElement('div');
            marco.className = 'pos-pestanas-marco';
            const pagina = document.createElement('iframe');
            pagina.title = nombre;
            pagina.src = opcion.dataset.url;
            pagina.addEventListener('load', () => {
                pestaña.editada = false;
                const documento = pagina.contentDocument;
                if (!documento?.body) return;
                const estilos = documento.createElement('style');
                estilos.textContent = '.erp-sidebar,.erp-sidebar-hover-zone,.sidebar-backdrop,.sidebar-toggle{display:none!important}.erp-content{margin-inline-start:0!important;width:100%!important}';
                documento.head.append(estilos);
                documento.addEventListener('input', e => {
                    if (e.target.closest('form[method="post" i]')) pestaña.editada = true;
                });
                documento.addEventListener('change', e => {
                    if (e.target.closest('form[method="post" i]')) pestaña.editada = true;
                });
            });
            marco.append(pagina);
            document.body.append(marco);
            pestaña.marco = marco;
        }
        pestañas.set(clave, pestaña);
        boton.addEventListener('click', () => elegir(pestaña));
        botonCerrar.addEventListener('click', () => cerrar(pestaña));
        elegir(pestaña);
    }

    for (const opcion of opciones) opcion.addEventListener('click', () => abrir(opcion));
    document.body.classList.add('pos-pestanas-activo');
    barra.hidden = false;
    abrir(opciones[0]);
    window.addEventListener('resize', ubicar);
    window.addEventListener('scroll', ubicar, {passive: true});
    if (window.ResizeObserver) {
        const tamaños = new ResizeObserver(ubicar);
        tamaños.observe(contenido);
        tamaños.observe(barra);
    }
})();

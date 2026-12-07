(() => {
    'use strict';

    const boton = document.getElementById('erpSidebarOrder');
    const menu = document.querySelector('#erpSidebar > .nav');
    if (!boton || !menu) return;

    const clave = boton.dataset.storageKey;
    const enlaces = () => Array.from(menu.querySelectorAll(':scope > .nav-link'));
    const destino = enlace => enlace.getAttribute('data-bs-target') || enlace.getAttribute('href');

    function grupo(enlace) {
        const selector = destino(enlace);
        if (!selector?.startsWith('#') || selector.length === 1) return [enlace];
        const submenu = document.getElementById(selector.slice(1));
        return submenu?.parentElement === menu && submenu.classList.contains('erp-submenu')
            ? [enlace, submenu] : [enlace];
    }

    try {
        const guardado = JSON.parse(localStorage.getItem(clave) || '[]');
        if (Array.isArray(guardado)) {
            const porDestino = new Map(enlaces().map(enlace => [destino(enlace), enlace]));
            for (const id of [...new Set(guardado)]) {
                const enlace = porDestino.get(id);
                if (!enlace) continue;
                menu.append(...grupo(enlace));
                porDestino.delete(id);
            }
            for (const enlace of porDestino.values()) menu.append(...grupo(enlace));
        }
    } catch {
        // El menú sigue disponible cuando el navegador bloquea el almacenamiento.
    }

    let editando = false;
    let arrastrado = null;
    const enlaceDe = evento => {
        const enlace = evento.target.closest('.nav-link');
        return enlace?.parentElement === menu ? enlace : null;
    };

    function mover(enlace, referencia, abajo) {
        if (enlace === referencia) return;
        const elementos = grupo(enlace);
        if (abajo) grupo(referencia).at(-1).after(...elementos);
        else referencia.before(...elementos);
        try {
            localStorage.setItem(clave, JSON.stringify(enlaces().map(destino)));
        } catch {
            // El nuevo orden sigue disponible durante esta visita.
        }
    }

    boton.addEventListener('click', () => {
        editando = !editando;
        arrastrado = null;
        boton.setAttribute('aria-pressed', String(editando));
        for (const enlace of enlaces()) enlace.draggable = editando;
    });

    menu.addEventListener('click', evento => {
        if (!editando || !enlaceDe(evento)) return;
        evento.preventDefault();
        evento.stopPropagation();
    }, true);

    menu.addEventListener('keydown', evento => {
        const enlace = enlaceDe(evento);
        if (!editando || !enlace || !['ArrowUp', 'ArrowDown'].includes(evento.key)) return;
        evento.preventDefault();
        const lista = enlaces();
        const abajo = evento.key === 'ArrowDown';
        const referencia = lista[lista.indexOf(enlace) + (abajo ? 1 : -1)];
        if (!referencia) return;
        mover(enlace, referencia, abajo);
        enlace.focus();
    });

    menu.addEventListener('dragstart', evento => {
        arrastrado = editando ? enlaceDe(evento) : null;
        if (!arrastrado) return;
        evento.dataTransfer.effectAllowed = 'move';
        evento.dataTransfer.setData('text/plain', destino(arrastrado));
    });
    menu.addEventListener('dragover', evento => {
        if (!arrastrado) return;
        const caja = menu.getBoundingClientRect();
        if (evento.clientY < caja.top + 30) menu.scrollTop -= 12;
        else if (evento.clientY > caja.bottom - 30) menu.scrollTop += 12;
        if (enlaceDe(evento)) evento.preventDefault();
    });
    menu.addEventListener('drop', evento => {
        const referencia = enlaceDe(evento);
        if (!arrastrado || !referencia) return;
        evento.preventDefault();
        const caja = referencia.getBoundingClientRect();
        mover(arrastrado, referencia, evento.clientY > caja.top + caja.height / 2);
        arrastrado = null;
    });
    menu.addEventListener('dragend', () => { arrastrado = null; });
})();

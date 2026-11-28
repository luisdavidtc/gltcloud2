(() => {
    'use strict';
    const lista = document.getElementById('listaAccesos');
    const selector = document.getElementById('moduloAcceso');
    const agregar = document.getElementById('agregarAcceso');
    const vacio = document.getElementById('accesosVacios');
    const plantilla = document.getElementById('plantillaAcceso');

    function actualizar() {
        const seleccion = new Set(Array.from(lista.querySelectorAll('[name="acceso"]'), campo => campo.value));
        for (const opcion of selector.options) {
            opcion.disabled = seleccion.has(opcion.value);
        }
        vacio.hidden = seleccion.size > 0;
        agregar.disabled = !selector.value;
        for (const fila of lista.children) {
            fila.querySelector('[data-accion="subir"]').disabled = !fila.previousElementSibling;
            fila.querySelector('[data-accion="bajar"]').disabled = !fila.nextElementSibling;
        }
    }

    selector.addEventListener('change', actualizar);
    agregar.addEventListener('click', () => {
        const opcion = selector.selectedOptions[0];
        if (!opcion.value || opcion.disabled) return;
        const fila = plantilla.content.firstElementChild.cloneNode(true);
        fila.querySelector('[name="acceso"]').value = opcion.value;
        fila.querySelector('[data-icono]').classList.add('bi-' + opcion.dataset.icono);
        fila.querySelector('[data-nombre]').textContent = opcion.textContent;
        for (const boton of fila.querySelectorAll('[data-accion]')) {
            boton.setAttribute('aria-label', boton.title + ' ' + opcion.textContent);
        }
        lista.append(fila);
        selector.value = '';
        actualizar();
        selector.focus();
    });

    lista.addEventListener('click', evento => {
        const boton = evento.target.closest('[data-accion]');
        if (!boton) return;
        const fila = boton.closest('li');
        const accion = boton.dataset.accion;
        if (accion === 'quitar') {
            fila.remove();
            selector.focus();
        } else if (accion === 'subir') {
            lista.insertBefore(fila, fila.previousElementSibling);
        } else if (fila.nextElementSibling) {
            lista.insertBefore(fila.nextElementSibling, fila);
        }
        actualizar();
        if (accion !== 'quitar') {
            (boton.disabled ? fila.querySelector('[data-accion="quitar"]') : boton).focus();
        }
    });
    actualizar();
})();

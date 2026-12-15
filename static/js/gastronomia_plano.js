const planoGastro = document.querySelector('[data-gastro-plano]');

if (planoGastro) {
    let mesaEnMovimiento = null;
    planoGastro.addEventListener('dragstart', (evento) => {
        const mesa = evento.target.closest('[data-mesa][draggable="true"]');
        if (!mesa || evento.target !== mesa) return;
        mesaEnMovimiento = mesa.dataset.mesa;
        evento.dataTransfer.effectAllowed = 'move';
        evento.dataTransfer.setData('text/plain', mesaEnMovimiento);
    });
    planoGastro.addEventListener('dragend', () => {
        mesaEnMovimiento = null;
    });
    planoGastro.addEventListener('dragover', (evento) => {
        if (mesaEnMovimiento) evento.preventDefault();
    });
    planoGastro.addEventListener('drop', (evento) => {
        if (!mesaEnMovimiento) return;
        evento.preventDefault();
        const limites = planoGastro.getBoundingClientRect();
        const columna = Math.min(8, Math.max(1, Math.floor((evento.clientX - limites.left) * 8 / limites.width) + 1));
        const fila = Math.min(8, Math.max(1, Math.floor((evento.clientY - limites.top) * 8 / limites.height) + 1));
        const formulario = document.querySelector(`[data-mover-mesa="${mesaEnMovimiento}"]`);
        if (!formulario) return;
        formulario.elements.fila.value = fila;
        formulario.elements.columna.value = columna;
        formulario.requestSubmit();
    });
}

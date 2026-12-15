const buscadorSalon = document.querySelector('#buscar-plato');
if (buscadorSalon) {
    const selector = buscadorSalon.form.querySelector('[name="plato"]');
    const normalizarSalon = (texto) => texto.normalize('NFD').replace(/\p{Diacritic}/gu, '').toLowerCase();
    const categoriaSalon = document.querySelector('#categoria-plato');
    function filtrarCartaSalon() {
        const termino = normalizarSalon(buscadorSalon.value.trim());
        for (const opcion of selector.options) {
            opcion.hidden = !!opcion.value && (
                !normalizarSalon(opcion.textContent).includes(termino) ||
                (!!categoriaSalon.value && opcion.dataset.categoria !== categoriaSalon.value)
            );
        }
        if (selector.selectedOptions[0]?.hidden) selector.value = '';
    }
    buscadorSalon.addEventListener('input', filtrarCartaSalon);
    categoriaSalon.addEventListener('change', filtrarCartaSalon);
}

if (document.querySelector('[data-salon-comandas]')) {
    window.setTimeout(() => window.location.reload(), 20000);
}

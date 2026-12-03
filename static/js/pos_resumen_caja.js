document.addEventListener('DOMContentLoaded', () => {
    const selector = document.getElementById('posResumenCaja');
    const detalle = document.getElementById('posTotalesCaja');
    if (!selector || !detalle) return;
    const importes = detalle.querySelectorAll('[data-total]');
    const error = detalle.querySelector('[data-error]');
    const formato = new Intl.NumberFormat('es-CO', {style: 'currency', currency: 'COP', maximumFractionDigits: 2, minimumFractionDigits: 0});
    let consulta;

    function alinearResumen() {
        const icono = selector.getBoundingClientRect();
        const ancho = document.documentElement.clientWidth;
        const margen = 8;
        const anchoPanel = Math.min(300, ancho - 2 * margen);
        const aLaDerecha = icono.right + margen + anchoPanel <= ancho - margen;
        const x = aLaDerecha ? icono.right + margen :
            Math.max(margen, Math.min(icono.left, ancho - anchoPanel - margen));
        const y = aLaDerecha ? Math.max(margen, icono.top) : icono.bottom + margen;
        detalle.style.setProperty('--pos-caja-resumen-x', x + 'px');
        detalle.style.setProperty('--pos-caja-resumen-y', y + 'px');
    }

    detalle.addEventListener('show.bs.modal', alinearResumen);
    window.addEventListener('resize', () => {
        if (detalle.classList.contains('show')) alinearResumen();
    });

    detalle.addEventListener('shown.bs.modal', async () => {
        consulta?.abort();
        consulta = new AbortController();
        const {signal} = consulta;
        importes.forEach(importe => { importe.textContent = '—'; });
        error.textContent = '';
        try {
            const respuesta = await fetch(selector.dataset.resumenUrl, {signal, cache: 'no-store'});
            if (!respuesta.ok || respuesta.redirected) throw new Error();
            const totales = await respuesta.json();
            if (signal.aborted) return;
            importes.forEach(importe => { importe.textContent = formato.format(totales[importe.dataset.total]); });
        } catch {
            if (!signal.aborted) {
                error.textContent = 'No se pudieron consultar los totales de caja.';
                importes.forEach(importe => { importe.textContent = 'Sin datos'; });
            }
        }
    });
    detalle.addEventListener('hide.bs.modal', () => consulta?.abort());

    try {
        const clave = 'glt:pos:resumen-al-abrir';
        const sesion = sessionStorage.getItem(clave);
        sessionStorage.removeItem(clave);
        if (sesion === selector.dataset.sesion) selector.click();
    } catch {}
});

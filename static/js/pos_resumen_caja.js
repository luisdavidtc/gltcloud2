document.addEventListener('DOMContentLoaded', () => {
    const selector = document.getElementById('posResumenCaja');
    const detalle = document.getElementById('posTotalesCaja');
    const importes = detalle.querySelectorAll('[data-total]');
    const error = detalle.querySelector('[data-error]');
    const formato = new Intl.NumberFormat('es-CO', {style: 'currency', currency: 'COP', maximumFractionDigits: 2, minimumFractionDigits: 0});
    let consulta;

    selector.addEventListener('shown.bs.dropdown', async () => {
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
    selector.addEventListener('hide.bs.dropdown', () => consulta?.abort());

    try {
        const clave = 'glt:pos:resumen-al-abrir';
        const sesion = sessionStorage.getItem(clave);
        sessionStorage.removeItem(clave);
        if (sesion === selector.dataset.sesion) selector.click();
    } catch {}
});

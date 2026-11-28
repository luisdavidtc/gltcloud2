(() => {
    const clave = 'glt:ventana-comprobante-compra';
    const formulario = document.querySelector('[data-abre-comprobante]');
    const enlace = document.querySelector('[data-compra-comprobante]');
    let pendiente;
    try {
        pendiente = sessionStorage.getItem(clave);
        sessionStorage.removeItem(clave);
    } catch {
        return;
    }

    const url = new URL(window.location.href);
    if (enlace && url.searchParams.get('comprobante') === '1') {
        window.open(enlace.href, pendiente || '_blank');
        url.searchParams.delete('comprobante');
        history.replaceState(history.state, '', url);
    }

    if (formulario) {
        if (pendiente) window.open('', pendiente)?.close();
        formulario.addEventListener('submit', event => {
            if (event.defaultPrevented || event.submitter?.value !== 'confirmar') return;
            const nombre = 'glt_compra_' + Date.now();
            const pestana = window.open('', nombre);
            if (!pestana) return;
            pestana.document.title = 'Comprobante de compra';
            pestana.document.body.textContent = 'Confirmando compra…';
            sessionStorage.setItem(clave, nombre);
        });
    }
})();

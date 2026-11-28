document.addEventListener('DOMContentLoaded', () => {
    const modal = document.querySelector('#modalConfirmarVenta[data-venta-exitosa]');
    const panel = document.getElementById('posVentaExitosa');
    if (!modal || !panel || !window.bootstrap) return;
    const fondo = document.createElement('div');
    fondo.className = 'pos-venta-exito-fondo';
    fondo.setAttribute('aria-hidden', 'true');
    document.body.append(fondo, modal);
    modal.addEventListener('hidden.bs.modal', () => {
        fondo.remove();
        modal.removeAttribute('data-venta-exitosa');
        modal.removeAttribute('aria-labelledby');
        panel.remove();
        document.getElementById('productoBuscar')?.focus();
    }, {once: true});
    panel.querySelectorAll('[data-aviso-venta]').forEach(form => {
        form.addEventListener('submit', async event => {
            event.preventDefault();
            const boton = form.querySelector('button');
            if (boton.disabled) return;
            boton.disabled = true;
            try {
                const respuesta = await fetch(form.action, {
                    method: 'POST', body: new FormData(form), headers: {Accept: 'application/json'},
                });
                if (!respuesta.ok || respuesta.redirected) throw new Error();
                const {avisos} = await respuesta.json();
                for (const aviso of avisos) window.erpToast(aviso.texto, aviso.tipo);
            } catch {
                window.erpToast('No se pudo confirmar el envío. Revisa el historial antes de reintentar.', 'warning');
            } finally {
                boton.disabled = false;
            }
        });
    });
    const compartir = panel.querySelector('[data-compartir-factura]');
    if (compartir && navigator.share && navigator.canShare) {
        compartir.addEventListener('toggle', async function preparar() {
            if (!compartir.open) return;
            compartir.removeEventListener('toggle', preparar);
            const boton = compartir.querySelector('[data-compartir-pdf]');
            try {
                const respuesta = await fetch(compartir.querySelector('[data-factura-pdf]').href);
                if (!respuesta.ok || !respuesta.headers.get('Content-Type')?.startsWith('application/pdf')) return;
                const archivo = new File([await respuesta.blob()], boton.dataset.nombre, {type: 'application/pdf'});
                const datos = {files: [archivo], text: boton.dataset.texto};
                if (!navigator.canShare(datos)) return;
                boton.classList.remove('d-none');
                boton.addEventListener('click', async () => {
                    try {
                        await navigator.share(datos);
                    } catch (error) {
                        if (error.name !== 'AbortError') window.erpToast('Descarga el PDF y adjúntalo en WhatsApp.', 'warning');
                    }
                });
            } catch {
                // Los botones de descarga y apertura del chat siguen disponibles.
            }
        });
    }
    bootstrap.Modal.getOrCreateInstance(modal).show();
});

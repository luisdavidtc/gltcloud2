/* Consulta el detalle protegido existente sin reemplazar el formulario ni sus scripts. */
document.addEventListener('DOMContentLoaded', function () {
    const root = document.getElementById('posDetailModal');
    const content = document.getElementById('posDetailContent');
    if (!root || !content || !window.bootstrap) return;
    const modal = bootstrap.Modal.getOrCreateInstance(root);
    let pending = null;
    document.querySelectorAll('[data-pos-detail]').forEach(function(button) {
        button.addEventListener('click', async function () {
            const url = new URL(button.dataset.url, location.origin);
            if (url.origin !== location.origin) return;
            if (pending) pending.abort();
            const controller = new AbortController(); pending = controller;
            content.textContent = 'Cargando detalle…';
            modal.show();
            try {
                const response = await fetch(url.href, {
                    credentials: 'same-origin', signal: controller.signal,
                    headers: {'X-Requested-With': 'XMLHttpRequest'}
                });
                // Login redirects or unexpected navigation must not render as a sale.
                if (!response.ok || new URL(response.url).pathname !== url.pathname) {
                    throw new Error('No se pudo acceder al detalle de la venta.');
                }
                const doc = new DOMParser().parseFromString(await response.text(), 'text/html');
                const main = doc.querySelector('main.erp-main');
                if (!main) throw new Error('El detalle no tiene un formato compatible.');
                main.querySelectorAll('script, iframe, object, embed, form').forEach(el => el.remove());
                // Retain existing print/void/detail links, opening separate tabs to preserve cart.
                main.querySelectorAll('a[href]').forEach(function(a) {
                    const href = new URL(a.getAttribute('href'), url.href);
                    if (href.origin !== location.origin || !['http:', 'https:'].includes(href.protocol)) {
                        a.removeAttribute('href'); return;
                    }
                    a.href = href.href; a.target = '_blank'; a.rel = 'noopener';
                });
                if (controller.signal.aborted) return;
                content.replaceChildren(...Array.from(main.childNodes));
            } catch (error) {
                if (error.name === 'AbortError') return;
                content.textContent = error.message || 'No se pudo cargar la venta.';
                const link = document.createElement('a');
                link.href = url.href; link.target = '_blank'; link.rel = 'noopener';
                link.className = 'btn btn-outline-primary d-block mt-3';
                link.textContent = 'Abrir detalle en otra pestaña'; content.appendChild(link);
            }
        });
    });
    root.addEventListener('hidden.bs.modal', function () {
        if (pending) pending.abort(); pending = null; content.replaceChildren();
    });
});

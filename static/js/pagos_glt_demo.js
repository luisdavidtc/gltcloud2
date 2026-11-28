document.addEventListener('DOMContentLoaded', () => {
    const abrir = document.getElementById('pagosGLTDemoAbrir');
    if (!abrir) return;

    const modal = document.getElementById('pagosGLTDemoModal');
    const total = document.getElementById('resumenTotal');
    const tipo = document.getElementById('posDocumentoTipo');

    // Bootstrap agrega el fondo al body. El modal debe compartir esa capa.
    document.body.appendChild(modal);
    const aviso = document.createElement('p');
    aviso.className = 'small text-danger mt-2 mb-0';
    aviso.setAttribute('role', 'status');
    aviso.hidden = true;
    abrir.insertAdjacentElement('afterend', aviso);

    function montoActual() {
        return total.textContent.trim().replace(/[^0-9.,]/g, '').replace(/[.]/g, '').replace(',', '.');
    }

    abrir.addEventListener('click', evento => {
        if (Number(montoActual()) > 0) {
            aviso.hidden = true;
            return;
        }
        evento.preventDefault();
        evento.stopPropagation();
        aviso.textContent = 'Añade un producto al carrito antes de generar el QR de prueba.';
        aviso.hidden = false;
    });
    new MutationObserver(() => {
        if (Number(montoActual()) > 0) aviso.hidden = true;
    }).observe(total, {childList: true, characterData: true, subtree: true});

    const qr = modal.querySelector('[data-demo-qr]');
    const estado = modal.querySelector('[data-demo-estado]');
    const referencia = modal.querySelector('[data-demo-referencia]');
    const acciones = [...modal.querySelectorAll('[data-demo-resultado]')];
    let intento;

    function sincronizarModo() {
        abrir.hidden = tipo.value !== 'pos';
    }
    new MutationObserver(sincronizarModo).observe(tipo, {attributes: true, attributeFilter: ['disabled']});
    sincronizarModo();

    modal.addEventListener('show.bs.modal', async () => {
        intento?.abort();
        const solicitud = new AbortController();
        intento = solicitud;
        const importe = total.textContent.trim();
        modal.querySelector('[data-demo-total]').textContent = importe;
        const monto = montoActual();
        qr.hidden = true;
        qr.removeAttribute('src');
        referencia.textContent = '';
        estado.textContent = 'Preparando QR de prueba…';
        acciones.forEach(boton => { boton.disabled = true; });

        try {
            const csrf = document.querySelector('#ventaForm [name=csrfmiddlewaretoken]').value;
            const respuesta = await fetch(abrir.dataset.demoUrl, {
                method: 'POST', headers: {'X-CSRFToken': csrf},
                body: new URLSearchParams({monto}), signal: solicitud.signal,
            });
            const datos = await respuesta.json();
            if (!respuesta.ok) throw new Error(datos.error || 'No se pudo generar el QR de prueba.');
            if (solicitud.signal.aborted) return;
            qr.src = datos.qr;
            qr.hidden = false;
            referencia.textContent = datos.referencia;
            estado.textContent = 'Esperando confirmación simulada';
            acciones.forEach(boton => { boton.disabled = false; });
        } catch (error) {
            if (!solicitud.signal.aborted) {
                estado.textContent = error instanceof SyntaxError ? 'No se pudo generar el QR de prueba.' : error.message;
            }
        }
    });
    modal.addEventListener('hidden.bs.modal', () => intento?.abort());
    acciones.forEach(boton => {
        boton.addEventListener('click', () => {
            estado.textContent = boton.dataset.demoResultado;
            qr.hidden = true;
            acciones.forEach(accion => { accion.disabled = true; });
        });
    });
});

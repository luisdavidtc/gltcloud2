(() => {
    window.CotizacionToast = (texto, exito) => window.erpToast(texto, exito ? 'success' : 'warning');
    const mostrarAvisos = () => {
        document.querySelectorAll('[data-cotizacion-notice]').forEach(aviso => {
            window.CotizacionToast(aviso.textContent.trim(), aviso.dataset.success === 'true');
            aviso.remove();
        });
    };
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', mostrarAvisos);
    else mostrarAvisos();
})();

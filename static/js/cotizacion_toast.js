(function () {
    'use strict';
    window.CotizacionToast = function (text, success) {
        let host = document.getElementById('cotizacionToastHost');
        if (!host) {
            host = document.createElement('div'); host.id = 'cotizacionToastHost';
            Object.assign(host.style, {position:'fixed',right:'1rem',bottom:'1rem',zIndex:'1090',maxWidth:'calc(100vw - 2rem)'});
            document.body.append(host);
        }
        const toast = document.createElement('div'); toast.className = 'toast show mb-2 shadow';
        toast.setAttribute('role', success ? 'status' : 'alert');
        toast.setAttribute('aria-live', success ? 'polite' : 'assertive');
        const body = document.createElement('div'); body.className = 'toast-body d-flex align-items-start gap-2';
        const icon = document.createElement('i'); icon.className = success ? 'bi bi-check-circle-fill text-success' : 'bi bi-exclamation-triangle-fill text-warning';
        icon.setAttribute('aria-hidden','true');
        const message = document.createElement('span'); message.textContent = text;
        const close = document.createElement('button'); close.type='button';close.className='btn-close ms-auto';close.setAttribute('aria-label','Cerrar notificación');
        close.addEventListener('click', () => toast.remove());
        body.append(icon,message,close);toast.append(body);host.append(toast);
        // Los fallos permanecen hasta que el usuario los cierre.
        if (success) setTimeout(() => toast.remove(), 10000);
    };
    document.querySelectorAll('[data-cotizacion-notice]').forEach(el => {
        window.CotizacionToast(el.textContent.trim(), el.dataset.success === 'true'); el.remove();
    });
})();

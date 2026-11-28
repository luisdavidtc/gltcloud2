/* ===========================================================
   GLT ERP Cloud — Sistema de notificaciones Toast (Fase 1)

   No reemplaza el backend: las vistas siguen usando
   messages.success()/error()/etc. de Django tal cual.
   Este script solo transforma la PRESENTACIÓN en el navegador:
   toma los <div class="erp-toast-source"> ya renderizados por
   base.html y los muestra como Toast en vez de alert inline.

   Si JavaScript está deshabilitado, los mensajes se siguen
   viendo como alerts normales de Bootstrap (no se ocultan
   por CSS, solo por JS) — no se pierde funcionalidad.
   =========================================================== */
(function () {
    'use strict';

    var ICONS = {
        success: 'bi-check-circle-fill',
        warning: 'bi-exclamation-triangle-fill',
        danger: 'bi-x-circle-fill',
        error: 'bi-x-circle-fill',
        info: 'bi-info-circle-fill'
    };

    var TAG_MAP = {
        error: 'danger' // Django usa "error", nuestro CSS usa "danger"
    };

    function getContainer() {
        var container = document.getElementById('erpToastContainer');
        if (!container) {
            container = document.createElement('div');
            container.id = 'erpToastContainer';
            container.className = 'erp-toast-container';
            container.setAttribute('aria-live', 'polite');
            document.body.appendChild(container);
        }
        return container;
    }

    function showToast(message, tag) {
        var type = TAG_MAP[tag] || tag || 'info';
        if (!ICONS[type]) type = 'info';

        var container = getContainer();
        var toast = document.createElement('div');
        toast.className = 'erp-toast erp-toast-' + type;
        toast.setAttribute('role', 'alert');

        toast.innerHTML =
            '<i class="bi ' + ICONS[type] + ' erp-toast-icon"></i>' +
            '<div class="erp-toast-body"></div>' +
            '<button type="button" class="erp-toast-close" aria-label="Cerrar">&times;</button>';
        toast.querySelector('.erp-toast-body').textContent = message;

        container.appendChild(toast);
        // Forzar reflow para que la animación de entrada corra
        requestAnimationFrame(function () {
            toast.classList.add('erp-toast-show');
        });

        var closeBtn = toast.querySelector('.erp-toast-close');
        var timer = setTimeout(function () { dismiss(toast); }, 5000);
        closeBtn.addEventListener('click', function () {
            clearTimeout(timer);
            dismiss(toast);
        });
    }

    function dismiss(toast) {
        toast.classList.remove('erp-toast-show');
        setTimeout(function () {
            if (toast.parentNode) toast.parentNode.removeChild(toast);
        }, 250);
    }

    function init() {
        var sources = document.querySelectorAll('.erp-toast-source');
        if (!sources.length) return;

        sources.forEach(function (el) {
            var tag = el.getAttribute('data-tag') || 'info';
            var text = el.getAttribute('data-message') || el.textContent.trim();
            showToast(text, tag);
            // Oculta el alert original (queda en el DOM por si JS falla a mitad de carga)
            el.style.display = 'none';
        });
    }

    // Exponer para uso futuro (ej. respuestas AJAX de formularios)
    window.erpToast = showToast;

    document.addEventListener('DOMContentLoaded', init);
})();

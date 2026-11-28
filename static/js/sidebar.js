/* ===========================================================
   GLT ERP Cloud — Comportamiento del sidebar (submenús)

   - Recuerda en localStorage qué submenú quedó abierto para que,
     al navegar a otra página dentro del mismo módulo, siga
     desplegado (el servidor ya lo abre por defecto vía
     `seccion_activa`; esto cubre el caso de que el usuario lo
     haya abierto/cerrado manualmente).
   - Resalta el sublink cuyo href coincide con la URL actual.
   No depende de vistas ni URLs nuevas: todo es progressive
   enhancement en el cliente.
   =========================================================== */
(function () {
    'use strict';

    var STORAGE_KEY = 'erpSidebarOpenSubmenu';

    function markActiveSubLink() {
        var currentPath = window.location.pathname;
        document.querySelectorAll('.erp-submenu .nav-link[href]').forEach(function (link) {
            var href = link.getAttribute('href');
            if (!href || href === '#') return;
            // data-exact="true": solo coincide con la URL exacta (lo usa
            // Gestión Municipal, cuyo enlace "Vista general" es prefijo de
            // las URLs de sus submódulos).
            var coincide = link.dataset.exact === 'true'
                ? currentPath === href
                : currentPath.indexOf(href) === 0;
            if (coincide) {
                link.classList.add('active');
            }
        });
    }

    function restoreOpenSubmenu() {
        var savedId = localStorage.getItem(STORAGE_KEY);
        if (!savedId) return;
        var submenu = document.getElementById(savedId);
        if (submenu && !submenu.classList.contains('show')) {
            submenu.classList.add('show');
            var toggle = document.querySelector('[data-bs-target="#' + savedId + '"], [href="#' + savedId + '"]');
            if (toggle) toggle.setAttribute('aria-expanded', 'true');
        }
    }

    function bindSubmenuEvents() {
        document.querySelectorAll('.erp-submenu').forEach(function (submenu) {
            submenu.addEventListener('shown.bs.collapse', function () {
                localStorage.setItem(STORAGE_KEY, submenu.id);
            });
            submenu.addEventListener('hidden.bs.collapse', function () {
                if (localStorage.getItem(STORAGE_KEY) === submenu.id) {
                    localStorage.removeItem(STORAGE_KEY);
                }
            });
        });
    }

    document.addEventListener('DOMContentLoaded', function () {
        restoreOpenSubmenu();
        bindSubmenuEvents();
        markActiveSubLink();
    });
})();

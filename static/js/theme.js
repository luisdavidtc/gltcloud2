/* ===========================================================
   theme.js — Alterna modo claro/oscuro (Rediseño visual GLT Cloud)

   Puramente aditivo: no depende de ningún otro script ni modifica
   ningún elemento fuera de <html data-bs-theme> y los botones
   #erpThemeToggle / .erp-theme-toggle. El modo claro sigue siendo
   el predeterminado en cada carga de página (no se fuerza el oscuro
   aunque haya quedado guardado, tal como pide el rediseño:
   "modo claro por defecto").
   =========================================================== */
(function () {
    var STORAGE_KEY = 'erpTheme';
    var toggles = Array.prototype.slice.call(
        document.querySelectorAll('#erpThemeToggle, .erp-theme-toggle')
    );
    if (!toggles.length) return;

    var html = document.documentElement;

    function applyTheme(theme) {
        html.setAttribute('data-bs-theme', theme);
        var title = theme === 'dark' ? 'Cambiar a modo claro' : 'Cambiar a modo oscuro';
        var iconClass = theme === 'dark' ? 'bi bi-sun' : 'bi bi-moon-stars';
        toggles.forEach(function (toggle) {
            var icon = toggle.querySelector('i');
            if (icon) {
                icon.className = iconClass;
            }
            toggle.setAttribute('title', title);
        });
    }

    // Restaura la preferencia guardada en ESTA sesión de navegador
    // (sessionStorage), sin forzar el oscuro por defecto en visitas
    // nuevas o en otros dispositivos.
    var saved = window.sessionStorage ? sessionStorage.getItem(STORAGE_KEY) : null;
    if (saved === 'dark') {
        applyTheme('dark');
    }

    toggles.forEach(function (toggle) {
        toggle.addEventListener('click', function () {
            var next = html.getAttribute('data-bs-theme') === 'dark' ? 'light' : 'dark';
            applyTheme(next);
            if (window.sessionStorage) {
                sessionStorage.setItem(STORAGE_KEY, next);
            }
        });
    });
})();

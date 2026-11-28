/* Portal Ciudadano (demostración): solo avisos visuales; no se envía ni guarda nada. */
(function () {
    'use strict';
    function aviso(texto) {
        var cont = document.getElementById('portalAvisos');
        if (!cont) return;
        var el = document.createElement('div');
        el.className = 'alert alert-warning shadow d-flex align-items-start gap-2 mb-2';
        el.setAttribute('role', 'alert');
        var ic = document.createElement('i'); ic.className = 'bi bi-cone-striped';
        var sp = document.createElement('span'); sp.textContent = texto;
        el.appendChild(ic); el.appendChild(sp);
        cont.appendChild(el);
        setTimeout(function () { el.remove(); }, 4500);
    }
    document.addEventListener('submit', function (e) {
        var f = e.target.closest('form[data-demo]');
        if (f) { e.preventDefault(); aviso(f.getAttribute('data-demo')); }
    });
    document.addEventListener('click', function (e) {
        var b = e.target.closest('[data-demo-accion]');
        if (b) { e.preventDefault(); aviso(b.getAttribute('data-demo-accion')); }
    });
})();

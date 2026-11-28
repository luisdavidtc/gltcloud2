/* ===========================================================
   GLT Cloud Municipal — comportamiento de las pantallas demostrativas.
   Fase 1: NO hay llamadas al servidor ni almacenamiento. Lo único que
   "funciona" es filtrar visualmente las filas de muestra y abrir el
   formulario de ejemplo. Toda acción de guardar/eliminar solo avisa
   "Funcionalidad en desarrollo".
   =========================================================== */
(function () {
    'use strict';

    var MSG_GUARDAR = 'Funcionalidad en desarrollo: no se guardó ningún dato.';
    var MSG_ELIMINAR = 'Funcionalidad en desarrollo: no se eliminó ningún registro.';

    function aviso(texto, tipo) {
        if (window.erpToast) { window.erpToast(texto, tipo || 'info'); } else { window.alert(texto); }
    }

    /* ---------- búsqueda y filtros sobre las filas de muestra ---------- */
    var tabla = document.getElementById('munTabla');
    function filtrar() {
        if (!tabla) return;
        var q = (document.getElementById('munBuscar') || { value: '' }).value.trim().toLowerCase();
        var selects = document.querySelectorAll('.mun-filtro');
        var visibles = 0;
        tabla.querySelectorAll('tbody tr[data-texto]').forEach(function (tr) {
            var ok = !q || tr.getAttribute('data-texto').indexOf(q) !== -1;
            selects.forEach(function (sel) {
                if (!ok || !sel.value) return;
                var celda = tr.children[parseInt(sel.getAttribute('data-col'), 10)];
                ok = !!celda && celda.textContent.trim() === sel.value;
            });
            tr.classList.toggle('d-none', !ok);
            if (ok) visibles += 1;
        });
        var vacio = document.getElementById('munSinResultados');
        if (vacio) vacio.classList.toggle('d-none', visibles !== 0);
        var cont = document.getElementById('munContador');
        if (cont) cont.textContent = String(visibles);
    }
    var buscar = document.getElementById('munBuscar');
    if (buscar) buscar.addEventListener('input', filtrar);
    document.querySelectorAll('.mun-filtro').forEach(function (s) { s.addEventListener('change', filtrar); });
    var limpiar = document.getElementById('munLimpiar');
    if (limpiar) limpiar.addEventListener('click', function () {
        if (buscar) buscar.value = '';
        document.querySelectorAll('.mun-filtro').forEach(function (s) { s.value = ''; });
        filtrar();
    });

    /* ---------- formulario de ejemplo (modal) ---------- */
    var modalEl = document.getElementById('munModalForm');
    var TITULOS = { nuevo: 'Registrar', ver: 'Ver registro', editar: 'Editar registro' };

    function abrirFormulario(modo, tr) {
        if (!modalEl || !window.bootstrap) return;
        var titulo = document.getElementById('munModalTitulo');
        titulo.textContent = TITULOS[modo] + ' — ' + titulo.getAttribute('data-base') + ' (demostración)';
        var campos = document.getElementById('munCampos');
        campos.disabled = (modo === 'ver');
        document.getElementById('munGuardar').classList.toggle('d-none', modo === 'ver');
        // Limpia y, si se abrió desde una fila, copia los textos de muestra.
        document.getElementById('munForm').reset();
        if (tr) {
            modalEl.querySelectorAll('[data-col]').forEach(function (campo) {
                var celda = tr.children[parseInt(campo.getAttribute('data-col'), 10)];
                if (!celda) return;
                var texto = celda.textContent.trim();
                if (campo.tagName === 'SELECT' || campo.type === 'text') campo.value = texto;
            });
        }
        window.bootstrap.Modal.getOrCreateInstance(modalEl).show();
    }

    document.addEventListener('click', function (e) {
        var abrir = e.target.closest('[data-mun-abrir]');
        if (abrir) {
            abrirFormulario(abrir.getAttribute('data-mun-abrir'), abrir.closest('tr'));
            return;
        }
        if (e.target.closest('[data-mun-eliminar]')) {
            aviso(MSG_ELIMINAR, 'warning');
        }
    });

    /* ---------- guardar: solo avisa, nunca envía ---------- */
    var form = document.getElementById('munForm');
    if (form) form.addEventListener('submit', function (e) {
        e.preventDefault();
        aviso(MSG_GUARDAR, 'warning');
        if (modalEl && window.bootstrap) {
            var inst = window.bootstrap.Modal.getInstance(modalEl);
            if (inst) inst.hide();
        }
    });
})();

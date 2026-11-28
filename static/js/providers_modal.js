/*
 * Modal «Nuevo proveedor» (AJAX): mismo patrón que clients_modal.js.
 * Uso:  ProveedoresModal.init({ onSuccess: proveedor => { ... } })
 * El endpoint responde {ok:true, proveedor:{id,nombre,razon_social,nit}} o
 * {ok:false, errores:{campo:[mensajes]}}. Evita dobles envíos.
 */
(function () {
  'use strict';
  window.ProveedoresModal = {
    init: function (opciones) {
      const modalEl = document.getElementById('modalNuevoProveedor');
      const form = document.getElementById('formNuevoProveedor');
      const errores = document.getElementById('modalProveedorErrores');
      if (!modalEl || !form) return;
      const modal = window.bootstrap ? bootstrap.Modal.getOrCreateInstance(modalEl) : null;
      let enviando = false;

      modalEl.addEventListener('shown.bs.modal', function () {
        errores.textContent = '';
        const primero = form.querySelector('input[name="razon_social"]');
        if (primero) primero.focus();
      });
      modalEl.addEventListener('hide.bs.modal', function (e) { if (enviando) e.preventDefault(); });
      modalEl.addEventListener('hidden.bs.modal', function () {
        form.reset(); errores.textContent = '';
        form.querySelectorAll('.is-invalid').forEach(el => el.classList.remove('is-invalid'));
      });

      form.addEventListener('submit', function (e) {
        e.preventDefault();
        if (enviando || !form.reportValidity()) return;
        enviando = true;
        const boton = form.querySelector('[type=submit]');
        boton.disabled = true;
        errores.textContent = '';
        form.querySelectorAll('.is-invalid').forEach(el => el.classList.remove('is-invalid'));
        const liberar = () => { enviando = false; boton.disabled = false; };

        fetch(form.dataset.crearUrl, {
          method: 'POST', body: new FormData(form), headers: { 'X-Requested-With': 'XMLHttpRequest' },
        })
          .then(r => r.json().then(d => ({ ok: r.ok, d: d })))
          .then(function (res) {
            liberar();
            if (res.ok && res.d.ok) {
              form.reset();
              if (modal) modal.hide();
              if (opciones && opciones.onSuccess) opciones.onSuccess(res.d.proveedor);
              return;
            }
            const mensajes = [];
            Object.entries(res.d.errores || {}).forEach(function ([campo, lista]) {
              const input = form.querySelector('[name="' + campo + '"]');
              if (input) input.classList.add('is-invalid');
              const etiqueta = input && input.dataset.label ? input.dataset.label + ': ' : '';
              (lista || []).forEach(m => mensajes.push(etiqueta + m));
            });
            errores.textContent = mensajes.length ? mensajes.join(' ') : (res.d.error || 'No se pudo crear el proveedor. Revisa los datos.');
          })
          .catch(function () { liberar(); errores.textContent = 'No se pudo conectar con el servidor. Intenta de nuevo.'; });
      });
    },
  };
})();

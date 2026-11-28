/*
 * client_list.js
 * Modal "Nuevo cliente" (AJAX) del módulo Clientes: crea el cliente sin
 * salir de la página (reutiliza `clients:client_create_ajax` y las
 * utilidades compartidas de clients_modal.js, igual que el modal de
 * Ventas) y refresca el listado al guardar.
 */
(function () {
    'use strict';

    const formNuevoCliente = document.getElementById('formNuevoClienteLista');
    if (!formNuevoCliente) return;

    const modalEl = document.getElementById('modalNuevoClienteLista');
    const modal = modalEl ? new bootstrap.Modal(modalEl) : null;
    const erroresEl = document.getElementById('listaClienteErrores');

    // Persona Natural / Jurídica: razón social va en "Nombre"; el
    // apellido solo aplica a Persona Natural (igual que en Ventas).
    const nombreLabel = document.getElementById('listaNombreLabel');
    const apellidoWrap = document.getElementById('listaApellidoWrap');
    formNuevoCliente.querySelectorAll('input[name="tipo_persona"]').forEach((radio) => {
        radio.addEventListener('change', () => {
            const esJuridica = radio.value === 'juridica' && radio.checked;
            if (radio.checked) {
                nombreLabel.innerHTML = esJuridica
                    ? 'Razón Social <span class="text-danger">*</span>'
                    : 'Nombre <span class="text-danger">*</span>';
                apellidoWrap.classList.toggle('d-none', esJuridica);
            }
            actualizarDV();
        });
    });

    // Documento + DV, con la misma lógica compartida que usa Ventas.
    const wrapDV = document.getElementById('listaWrapDigitoVerificacion');
    const inputDV = document.getElementById('listaDigitoVerificacion');
    const selectTipoIdentificacion = document.getElementById('listaTipoIdentificacion');
    const actualizarDV = window.ClientesModal
        ? window.ClientesModal.wireDigitoVerificacion({
            form: formNuevoCliente,
            wrapEl: wrapDV,
            inputEl: inputDV,
            tipoIdentificacionSelect: selectTipoIdentificacion,
        })
        : function () {};

    function refrescarListado() {
        fetch(window.location.href, { headers: { 'X-Requested-With': 'XMLHttpRequest' } })
            .then((r) => r.text())
            .then((html) => {
                const doc = new DOMParser().parseFromString(html, 'text/html');
                const nuevoBody = doc.getElementById('tablaClientesBody');
                const nuevaPaginacion = doc.getElementById('paginacionClientes');
                const body = document.getElementById('tablaClientesBody');
                const paginacion = document.getElementById('paginacionClientes');
                if (nuevoBody && body) body.innerHTML = nuevoBody.innerHTML;
                if (nuevaPaginacion && paginacion) paginacion.innerHTML = nuevaPaginacion.innerHTML;
            })
            .catch(() => {
                // Si el refresco AJAX falla por cualquier motivo, no se
                // pierde el cliente ya creado; solo recargamos la página.
                window.location.reload();
            });
    }

    if (modalEl) {
        modalEl.addEventListener('hidden.bs.modal', () => {
            formNuevoCliente.reset();
            erroresEl.innerHTML = '';
            nombreLabel.innerHTML = 'Nombre <span class="text-danger">*</span>';
            apellidoWrap.classList.remove('d-none');
            actualizarDV();
        });
    }

    formNuevoCliente.addEventListener('submit', function (e) {
        e.preventDefault();
        erroresEl.innerHTML = '';
        window.ClientesModal.enviarClienteAjax({
            form: formNuevoCliente,
            url: formNuevoCliente.dataset.crearUrl,
            onSuccess: function () {
                modal && modal.hide();
                if (window.erpToast) window.erpToast('Cliente creado correctamente.', 'success');
                refrescarListado();
            },
            onError: function (errores) {
                const mensajes = [];
                Object.values(errores).forEach((lista) => lista.forEach((m) => mensajes.push(m)));
                erroresEl.innerHTML = mensajes.length
                    ? mensajes.map((m) => '<div>' + m + '</div>').join('')
                    : '<div>No se pudo crear el cliente. Revisa los datos.</div>';
            },
            onNetworkError: function () {
                erroresEl.innerHTML = '<div>No se pudo conectar con el servidor. Intenta de nuevo.</div>';
            },
        });
    });
})();

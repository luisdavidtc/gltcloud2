/*
 * clients_modal.js
 * Utilidades compartidas para los formularios de "Nuevo cliente" que se
 * envían por AJAX contra `clients:client_create_ajax`.
 *
 * Se usa tanto en el modal "Nuevo cliente" de Ventas (sale_form.js) como
 * en el modal "Nuevo cliente" del módulo Clientes (client_list.html), para
 * no duplicar la lógica de mostrar/ocultar el Dígito de Verificación (DV)
 * ni el envío por fetch con manejo de errores del formulario.
 */
window.ClientesModal = (function () {
    'use strict';

    /**
     * Muestra/oculta el campo DV según Persona Jurídica + tipo de
     * identificación NIT, y lo limpia cuando queda oculto.
     * Devuelve la función `actualizar` por si se necesita llamar manualmente
     * (por ejemplo, tras reiniciar el formulario).
     */
    function wireDigitoVerificacion({ form, wrapEl, inputEl, tipoIdentificacionSelect }) {
        if (!form || !wrapEl || !tipoIdentificacionSelect) {
            return function actualizar() {};
        }

        function actualizar() {
            const tipoPersonaChecked = form.querySelector('input[name="tipo_persona"]:checked');
            const esJuridica = !!tipoPersonaChecked && tipoPersonaChecked.value === 'juridica';
            const esNit = tipoIdentificacionSelect.value === 'nit';
            const mostrar = esJuridica && esNit;
            wrapEl.classList.toggle('d-none', !mostrar);
            if (!mostrar && inputEl) {
                inputEl.value = '';
            }
        }

        form.querySelectorAll('input[name="tipo_persona"]').forEach((radio) => {
            radio.addEventListener('change', actualizar);
        });
        tipoIdentificacionSelect.addEventListener('change', actualizar);
        actualizar();
        return actualizar;
    }

    /**
     * Envía `form` por fetch (POST, FormData) a `url` y llama a
     * `onSuccess(cliente)` u `onError(erroresPorCampo)` según la respuesta
     * JSON de `client_create_ajax`. `onNetworkError` es opcional, para
     * fallos de conexión.
     */
    function enviarClienteAjax({ form, url, onSuccess, onError, onNetworkError }) {
        if (!form || !url) return;
        fetch(url, { method: 'POST', body: new FormData(form) })
            .then((r) => r.json())
            .then((data) => {
                if (data.ok) {
                    onSuccess && onSuccess(data.cliente);
                } else {
                    onError && onError(data.errores || {});
                }
            })
            .catch(() => {
                onNetworkError && onNetworkError();
            });
    }

    return { wireDigitoVerificacion, enviarClienteAjax };
})();

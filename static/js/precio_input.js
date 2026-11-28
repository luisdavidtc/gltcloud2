(function () {
    'use strict';

    function importePrecio(valor) {
        const entrada = valor.trim();
        const importe = entrada.replace(/^\$\s*/, '');
        if (/^-?(?:[0-9]{1,3}(?:\.[0-9]{3})+|[0-9]+)(?:,[0-9]{1,2})?$/.test(importe)) {
            return importe.replace(/\./g, '').replace(',', '.');
        }
        if (!entrada.startsWith('$') && /^-?[0-9]+\.[0-9]{1,2}$/.test(importe)) {
            return importe;
        }
        return null;
    }

    function vincularPrecio(campo) {
        function formatear() {
            const importe = importePrecio(campo.value);
            if (importe === null) return;
            const [entero, centavos] = importe.split('.');
            campo.value = '$ ' + entero.replace(/\B(?=(\d{3})+(?!\d))/g, '.') +
                (centavos ? ',' + centavos : '');
        }
        campo.addEventListener('blur', formatear);
        formatear();
    }

    window.gltPrecio = { importePrecio, vincularPrecio };
})();

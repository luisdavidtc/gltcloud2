/*
 * product_form.js
 * Lógica del formulario de producto:
 * - Filas dinámicas de "Más cargos compras" (nombre + % libres).
 * - Mostrar/ocultar el % de impuesto según la clasificación tributaria
 *   elegida (Gravado/Excluido/Exento), tanto en compra como en venta.
 * - Mostrar/ocultar el % de Impoconsumo según si se activa o no.
 * - Vista previa en vivo de la base sin IVA (precio + impuesto de
 *   venta si el producto es Gravado), calculada en el navegador, sin
 *   recargar la página.
 */
(function () {
    'use strict';

    const form = document.getElementById('productoForm');
    if (!form) return;

    const unidad = form.elements.unidad_medida;
    if (unidad) {
        const actualizarPaso = () => {
            for (const campo of [form.elements.stock, form.elements.stock_minimo]) {
                if (campo) campo.step = unidad.value === 'UND' ? '1' : '0.001';
            }
        };
        unidad.addEventListener('change', actualizarPaso);
        actualizarPaso();
    }

    // --- Filas dinámicas de cargos adicionales de compra ---
    const cargosBody = document.getElementById('cargosAdicionalesBody');
    const filaTemplate = document.getElementById('filaCargoTemplate');
    const btnAgregarCargo = document.getElementById('btnAgregarCargo');

    function agregarFilaCargo(nombre, porcentaje) {
        const nodo = filaTemplate.content.cloneNode(true);
        const inputNombre = nodo.querySelector('input[name="cargo_nombres[]"]');
        const inputPorcentaje = nodo.querySelector('input[name="cargo_porcentajes[]"]');
        if (nombre) inputNombre.value = nombre;
        if (porcentaje !== undefined && porcentaje !== null) inputPorcentaje.value = porcentaje;
        nodo.querySelector('.btn-quitar-cargo').addEventListener('click', function (ev) {
            ev.target.closest('.fila-cargo').remove();
        });
        cargosBody.appendChild(nodo);
    }

    if (btnAgregarCargo) {
        btnAgregarCargo.addEventListener('click', function () {
            agregarFilaCargo('', '');
        });
    }

    // Precarga de cargos ya existentes (al editar un producto).
    const dataEl = document.getElementById('cargosExistentesData');
    if (dataEl) {
        try {
            const existentes = JSON.parse(dataEl.textContent);
            if (Array.isArray(existentes)) {
                existentes.forEach(function (c) {
                    agregarFilaCargo(c.nombre, c.porcentaje);
                });
            }
        } catch (e) {
            // Si no hay cargos previos (o el JSON viene vacío), no se agrega ninguna fila.
        }
    }

    // --- Mostrar/ocultar % de impuesto según la clasificación tributaria ---
    function vincularClasificacion(selectId, grupoId) {
        const select = document.getElementById(selectId);
        const grupo = document.getElementById(grupoId);
        if (!select || !grupo) return;
        function actualizar() {
            grupo.style.display = select.value === 'gravado' ? '' : 'none';
        }
        select.addEventListener('change', actualizar);
        actualizar();
    }

    vincularClasificacion('id_tipo_iva_compra', 'grupoImpuestoCompra');
    vincularClasificacion('id_tipo_iva_venta', 'grupoImpuestoVenta');

    // --- Mostrar/ocultar % de Impoconsumo ---
    const selectImpoconsumo = document.getElementById('id_aplica_impoconsumo_compra');
    const grupoImpoconsumo = document.getElementById('grupoImpoconsumoCompra');
    if (selectImpoconsumo && grupoImpoconsumo) {
        function actualizarImpoconsumo() {
            grupoImpoconsumo.style.display = selectImpoconsumo.value === 'True' ? '' : 'none';
        }
        selectImpoconsumo.addEventListener('change', actualizarImpoconsumo);
        actualizarImpoconsumo();
    }

    // --- Vista previa en vivo de la base sin IVA ---
    const { importePrecio, vincularPrecio } = window.gltPrecio;
    document.querySelectorAll('#productoForm [data-precio]').forEach(vincularPrecio);

    document.querySelectorAll('#productoForm[data-producto-nuevo] input[type="text"]:not([data-precio]), #productoForm[data-producto-nuevo] textarea').forEach(function (campo) {
        campo.addEventListener('input', function (evento) {
            if (evento.isComposing) return;
            const inicio = campo.selectionStart;
            const fin = campo.selectionEnd;
            const valor = campo.value;
            const mayuscula = valor.toUpperCase();
            if (valor === mayuscula) return;
            campo.value = mayuscula;
            campo.setSelectionRange(valor.slice(0, inicio).toUpperCase().length,
                                    valor.slice(0, fin).toUpperCase().length);
        });
    });

    const precioVenta = document.getElementById('id_precio_venta');
    const tipoIvaVenta = document.getElementById('id_tipo_iva_venta');
    const impuestoVentaPct = document.getElementById('id_impuesto_venta_porcentaje');
    const previewClasificacion = document.getElementById('previewClasificacionVenta');
    const previewValor = document.getElementById('previewValorVenta');

    const ETIQUETAS_CLASIFICACION = {
        gravado: 'Gravado',
        excluido: 'Excluido',
        exento: 'Exento',
    };

    function formatear(valor) {
        const n = Math.round(parseFloat(valor) || 0);
        return '$ ' + n.toLocaleString('es-CO');
    }

    function actualizarVistaPrevia() {
        if (!precioVenta || !tipoIvaVenta || !previewValor) return;
        const total = Number(importePrecio(precioVenta.value)) || 0;
        const clasificacion = tipoIvaVenta.value;
        const porcentaje = clasificacion === 'gravado' ? (parseFloat(impuestoVentaPct.value) || 0) : 0;
        const base = total / (1 + porcentaje / 100);
        if (previewClasificacion) {
            previewClasificacion.textContent = ETIQUETAS_CLASIFICACION[clasificacion] || clasificacion;
        }
        previewValor.textContent = formatear(base);
    }

    [precioVenta, tipoIvaVenta, impuestoVentaPct].forEach(function (el) {
        if (el) el.addEventListener('input', actualizarVistaPrevia);
        if (el) el.addEventListener('change', actualizarVistaPrevia);
    });
    actualizarVistaPrevia();
})();

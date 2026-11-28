/**
 * Módulo de Movimientos de Caja (Fase 2).
 *
 * Vive en el detalle de una sesión de caja abierta: permite registrar
 * un movimiento desde un modal de Bootstrap 5 (sin navegar a otra
 * página), y refresca la tabla de movimientos y las tarjetas de
 * resumen (saldo inicial, ingresos, egresos, saldo actual) con la
 * respuesta del propio POST, sin recargar la pantalla.
 *
 * Sigue el mismo patrón que static/js/cash_register.js (fetch +
 * cookie CSRF + modal Bootstrap), para mantener consistencia con el
 * resto del ERP.
 */

(function () {
    'use strict';

    function obtenerCookie(nombre) {
        const valor = `; ${document.cookie}`;
        const partes = valor.split(`; ${nombre}=`);
        if (partes.length === 2) return partes.pop().split(';').shift();
        return null;
    }

    document.addEventListener('DOMContentLoaded', function () {
        const card = document.getElementById('movimientosCajaCard');
        if (!card) return; // No estamos en el detalle de una sesión de caja

        const listUrl = card.dataset.listUrl;
        const createUrl = card.dataset.createUrl;
        const simbolo = card.dataset.simbolo || '$';

        const movimientosBody = document.getElementById('movimientosBody');
        const movimientosVacio = document.getElementById('movimientosVacio');
        const alertaMovimientos = document.getElementById('alertaMovimientos');

        const resumenSaldoInicial = document.getElementById('resumenSaldoInicial');
        const resumenTotalIngresos = document.getElementById('resumenTotalIngresos');
        const resumenTotalEgresos = document.getElementById('resumenTotalEgresos');
        const resumenSaldoActual = document.getElementById('resumenSaldoActual');

        const modalEl = document.getElementById('modalNuevoMovimiento');
        const form = document.getElementById('formNuevoMovimiento');
        // El botón "Nuevo Movimiento" (y por lo tanto el modal y el
        // formulario) solo se renderizan si el usuario tiene permiso
        // para registrar movimientos en esta sesión.
        const modal = modalEl ? new bootstrap.Modal(modalEl) : null;
        const alertaNuevoMovimiento = document.getElementById('alertaNuevoMovimiento');
        const btnGuardarMovimiento = document.getElementById('btnGuardarMovimiento');

        function formatearMoneda(valor) {
            const n = parseFloat(valor) || 0;
            return simbolo + n.toLocaleString('es-CO', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
        }

        function limpiarErrores() {
            alertaNuevoMovimiento.classList.add('d-none');
            alertaNuevoMovimiento.textContent = '';
            form.querySelectorAll('.is-invalid').forEach((el) => el.classList.remove('is-invalid'));
        }

        function mostrarErrores(errores) {
            const mensajes = [];
            Object.keys(errores || {}).forEach((campo) => {
                const input = document.getElementById(`id_${campo}_movimiento`);
                if (input) input.classList.add('is-invalid');
                errores[campo].forEach((err) => mensajes.push(err.message || err));
            });
            alertaNuevoMovimiento.textContent = mensajes.length
                ? mensajes.join(' ')
                : 'No se pudo registrar el movimiento. Revisa los datos.';
            alertaNuevoMovimiento.classList.remove('d-none');
        }

        function pintarResumen(resumen) {
            if (!resumen) return;
            resumenSaldoInicial.textContent = formatearMoneda(resumen.saldo_inicial);
            resumenTotalIngresos.textContent = formatearMoneda(resumen.total_ingresos);
            resumenTotalEgresos.textContent = formatearMoneda(resumen.total_egresos);
            resumenSaldoActual.textContent = formatearMoneda(resumen.saldo_actual);
        }

        function filaMovimiento(m) {
            const claseBadge = m.suma
                ? 'badge bg-success-subtle text-success-emphasis'
                : 'badge bg-danger-subtle text-danger-emphasis';
            const tr = document.createElement('tr');
            tr.innerHTML = `
                <td>${m.fecha_hora}</td>
                <td><span class="${claseBadge}">${m.tipo_display}</span></td>
                <td>${m.concepto}</td>
                <td class="text-end">${formatearMoneda(m.valor)}</td>
                <td>${m.usuario}</td>
            `;
            return tr;
        }

        function pintarMovimientos(movimientos) {
            if (!movimientosBody) return;
            movimientosBody.innerHTML = '';
            if (!movimientos || movimientos.length === 0) {
                movimientosVacio.classList.remove('d-none');
                return;
            }
            movimientosVacio.classList.add('d-none');
            movimientos.forEach((m) => movimientosBody.appendChild(filaMovimiento(m)));
        }

        function mostrarExito(mensaje) {
            alertaMovimientos.textContent = mensaje;
            alertaMovimientos.classList.remove('d-none');
            window.setTimeout(() => alertaMovimientos.classList.add('d-none'), 4000);
        }

        if (form) {
            form.addEventListener('submit', function (evento) {
                evento.preventDefault();
                limpiarErrores();
                btnGuardarMovimiento.disabled = true;

                const datos = new FormData(form);
                fetch(createUrl, {
                    method: 'POST',
                    headers: { 'X-CSRFToken': obtenerCookie('csrftoken') },
                    body: datos,
                })
                    .then((resp) => resp.json().then((data) => ({ status: resp.status, data })))
                    .then(({ status, data }) => {
                        if (status === 200 && data.ok) {
                            modal.hide();
                            form.reset();
                            pintarResumen(data.resumen);
                            pintarMovimientos(data.movimientos);
                            mostrarExito(data.mensaje || 'Movimiento registrado correctamente.');
                        } else if (data.errors) {
                            mostrarErrores(data.errors);
                        } else {
                            alertaNuevoMovimiento.textContent = data.error || 'No se pudo registrar el movimiento.';
                            alertaNuevoMovimiento.classList.remove('d-none');
                        }
                    })
                    .catch(() => {
                        // No fue posible completar el guardado por AJAX. Antes
                        // de recargar toda la página, se intenta al menos
                        // refrescar la tabla/resumen (GET, sin efectos
                        // secundarios); si eso también falla, se hace una
                        // recarga controlada como último recurso.
                        fetch(listUrl)
                            .then((resp) => resp.json())
                            .then((data) => {
                                pintarResumen(data.resumen);
                                pintarMovimientos(data.movimientos);
                            })
                            .catch(() => window.location.reload());
                    })
                    .finally(() => {
                        btnGuardarMovimiento.disabled = false;
                    });
            });

            if (modalEl) {
                modalEl.addEventListener('hidden.bs.modal', limpiarErrores);
            }
        }
    });
})();

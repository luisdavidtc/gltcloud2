/**
 * Módulo de Caja: cualquier elemento con `[data-caja-trigger]` (el
 * "Caja" del sidebar, y los botones "Abrir caja" que aparecen en Ventas
 * y Servicio Técnico cuando no hay sesión abierta) consulta el estado
 * actual (AJAX) y muestra el modal de apertura o el modal informativo
 * de "ya existe una caja abierta", sin navegar a otra página ni hacer
 * un GET/enlace directo al endpoint (que solo acepta POST). Al abrir la
 * caja con éxito, actualiza el badge de estado del sidebar (si está
 * presente en la página) sin recargar la pantalla.
 */

function obtenerCookie(nombre) {
    const valor = `; ${document.cookie}`;
    const partes = valor.split(`; ${nombre}=`);
    if (partes.length === 2) return partes.pop().split(';').shift();
    return null;
}

document.addEventListener('DOMContentLoaded', function () {
    const triggers = document.querySelectorAll('[data-caja-trigger]');
    if (!triggers.length) return; // Ninguna página tiene un botón de Caja

    const modalAbrirCajaEl = document.getElementById('modalAbrirCaja');
    const modalCajaYaAbiertaEl = document.getElementById('modalCajaYaAbierta');
    if (!modalAbrirCajaEl || !modalCajaYaAbiertaEl) return; // Sin permiso al módulo de Caja

    const modalAbrirCaja = new bootstrap.Modal(modalAbrirCajaEl);
    const modalCajaYaAbierta = new bootstrap.Modal(modalCajaYaAbiertaEl);

    const formAbrirCaja = document.getElementById('formAbrirCaja');
    const alertaAbrirCaja = document.getElementById('alertaAbrirCaja');
    const inputSaldoInicial = document.getElementById('id_saldo_inicial');
    const btnGuardarCaja = document.getElementById('btnGuardarCaja');
    const cajaEstadoBadge = document.getElementById('cajaEstadoBadge');
    const detalleCajaYaAbierta = document.getElementById('detalleCajaYaAbierta');
    const btnVerCajaAbierta = document.getElementById('btnVerCajaAbierta');
    const btnCerrarCajaActiva = document.getElementById('btnCerrarCajaActiva');

    // El botón que se usó para abrir el flujo determina a qué URLs
    // apuntar (todos los triggers usan las mismas URLs en la práctica,
    // pero se lee del propio elemento para no asumirlo).
    let abrirUrlActivo = null;
    let recargarAlExito = false;
    const posSinCaja = Boolean(document.querySelector('[data-resumen-pos-al-abrir]'));


    function actualizarIndicadorCaja(abierta) {
        if (!cajaEstadoBadge) return;
        if (cajaEstadoBadge.hasAttribute('data-caja-indicator')) {
            cajaEstadoBadge.style.backgroundColor = abierta ? '#198754' : '#dc3545';
            const button = cajaEstadoBadge.closest('button');
            if (button) {
                button.title = abierta ? 'Caja abierta' : 'Caja cerrada';
                button.setAttribute('aria-label', abierta ? 'Caja abierta: consultar sesión' : 'Caja cerrada: abrir caja');
            }
        } else {
            // Compatibilidad con plantillas anteriores durante el despliegue.
            cajaEstadoBadge.textContent = abierta ? 'CAJA ABIERTA' : 'CAJA CERRADA';
            cajaEstadoBadge.classList.toggle('bg-success', abierta);
            cajaEstadoBadge.classList.toggle('bg-secondary', !abierta);
        }
    }

    function mostrarInfoCajaAbierta(sesion) {
        detalleCajaYaAbierta.replaceChildren();
        for (const [etiqueta, valor] of [
            ['Caja', sesion.caja_nombre],
            ['N.º sesión', sesion.numero],
            ['Abierta', sesion.fecha_apertura],
            ['Saldo inicial', sesion.saldo_inicial],
        ]) {
            const fila = document.createElement('li');
            const titulo = document.createElement('strong');
            titulo.textContent = etiqueta + ': ';
            fila.append(titulo, valor);
            detalleCajaYaAbierta.append(fila);
        }
        btnVerCajaAbierta.href = sesion.detalle_url;
        if (btnCerrarCajaActiva) btnCerrarCajaActiva.href = sesion.cierre_url;
        modalCajaYaAbierta.show();
    }

    triggers.forEach(function (trigger) {
        trigger.addEventListener('click', function (evento) {
            evento.preventDefault();
            const estadoUrl = trigger.dataset.estadoUrl;
            abrirUrlActivo = trigger.dataset.abrirUrl;
            recargarAlExito = trigger.dataset.recargarAlExito === 'true';

            fetch(estadoUrl)
                .then((resp) => resp.json())
                .then((data) => {
                    actualizarIndicadorCaja(Boolean(data.abierta));
                    if (data.abierta) {
                        mostrarInfoCajaAbierta(data.sesion);
                    } else {
                        actualizarIndicadorCaja(false);
                        formAbrirCaja.reset();
                        const selector = document.getElementById('id_caja_apertura');
                        selector.replaceChildren(new Option('Selecciona una caja', ''));
                        for (const caja of data.cajas || []) {
                            selector.add(new Option(caja.nombre, caja.id));
                        }
                        selector.disabled = !data.caja_requerida;
                        selector.required = Boolean(data.caja_requerida);
                        document.getElementById('selectorCajaApertura').hidden = selector.disabled;
                        if (selector.options.length === 2) selector.selectedIndex = 1;
                        alertaAbrirCaja.classList.add('d-none');
                        if (selector.required && selector.options.length === 1) {
                            alertaAbrirCaja.textContent = 'No tienes cajas disponibles para esta sucursal.';
                            alertaAbrirCaja.classList.remove('d-none');
                        }
                        inputSaldoInicial.classList.remove('is-invalid');
                        modalAbrirCaja.show();
                    }
                })
                .catch(() => {
                    alertaAbrirCaja.textContent = 'No se pudo consultar el estado de caja. Intenta nuevamente.';
                    alertaAbrirCaja.classList.remove('d-none');
                    modalAbrirCaja.show();
                });
        });
    });

    formAbrirCaja.addEventListener('submit', function (evento) {
        evento.preventDefault();
        if (!abrirUrlActivo) return; // El modal no fue abierto por un trigger conocido
        alertaAbrirCaja.classList.add('d-none');
        inputSaldoInicial.classList.remove('is-invalid');
        btnGuardarCaja.disabled = true;

        const datos = new FormData(formAbrirCaja);
        fetch(abrirUrlActivo, {
            method: 'POST',
            headers: { 'X-CSRFToken': obtenerCookie('csrftoken') },
            body: datos,
        })
            .then((resp) => resp.json().then((data) => ({ status: resp.status, data })))
            .then(({ data }) => {
                if (data.ok) {
                    // Éxito: cerrar modal. En páginas que quedaron
                    // bloqueadas por falta de caja (ej. Nueva venta) se
                    // recarga para mostrar el formulario real; en el resto
                    // (ej. el badge del sidebar) se actualiza en el sitio.
                    modalAbrirCaja.hide();
                    if (recargarAlExito || posSinCaja) {
                        if (posSinCaja && data.sesion?.numero) {
                            try {
                                sessionStorage.setItem('glt:pos:resumen-al-abrir', data.sesion.numero);
                            } catch {}
                        }
                        window.location.reload();
                        return;
                    }
                    actualizarIndicadorCaja(true);
                    mostrarMensajeExito(data.mensaje);
                } else if (data.ya_abierta) {
                    modalAbrirCaja.hide();
                    mostrarInfoCajaAbierta(data.sesion);
                } else if (data.errors && data.errors.saldo_inicial) {
                    inputSaldoInicial.classList.add('is-invalid');
                    document.getElementById('errorSaldoInicial').textContent = data.errors.saldo_inicial[0];
                } else {
                    alertaAbrirCaja.textContent = data.error || (data.errors ? Object.values(data.errors).flat().join(' ') : 'No se pudo abrir la caja. Verifica los datos ingresados.');
                    alertaAbrirCaja.classList.remove('d-none');
                }
            })
            .catch(() => {
                alertaAbrirCaja.textContent = 'Ocurrió un error de conexión. Intenta nuevamente.';
                alertaAbrirCaja.classList.remove('d-none');
            })
            .finally(() => {
                btnGuardarCaja.disabled = false;
            });
    });

    function mostrarMensajeExito(texto) {
        // Reutiliza el mismo patrón visual de las alertas de Django
        // messages ya presentes en <main class="erp-main">. Si la página
        // actual no recarga tras abrir la caja (ej. Ventas, que sigue en
        // la misma pantalla), esta alerta es la única confirmación visible.
        const main = document.querySelector('main.erp-main');
        if (!main) return;
        const alerta = document.createElement('div');
        alerta.className = 'alert alert-success alert-dismissible fade show';
        alerta.setAttribute('role', 'alert');
        alerta.innerHTML = `${texto} <button type="button" class="btn-close" data-bs-dismiss="alert" aria-label="Cerrar"></button>`;
        main.prepend(alerta);
    }
});

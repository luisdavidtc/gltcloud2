/**
 * Modal "Acceso protegido" (security/gate.html).
 *
 * Paso 1: el usuario confirma y se envía el código de 6 dígitos por
 * correo (AJAX a security:enviar_codigo).
 * Paso 2: el usuario ingresa el código recibido y se valida (AJAX a
 * security:validar_codigo). Si es correcto, se redirige a
 * `window.ERP_SECURITY_GATE.destino`.
 */

function obtenerCookieSeguridad(nombre) {
    const valor = `; ${document.cookie}`;
    const partes = valor.split(`; ${nombre}=`);
    if (partes.length === 2) return partes.pop().split(';').shift();
    return null;
}

document.addEventListener('DOMContentLoaded', function () {
    const config = window.ERP_SECURITY_GATE;
    if (!config) return;

    const modalEl = document.getElementById('modalAccesoProtegido');
    if (!modalEl) return;
    const modal = new bootstrap.Modal(modalEl);

    const alerta = document.getElementById('alertaSeguridad');
    const pasoEnviar = document.getElementById('pasoEnviar');
    const pasoValidar = document.getElementById('pasoValidar');
    const btnEnviar = document.getElementById('btnEnviarCodigo');
    const btnValidar = document.getElementById('btnValidarCodigo');
    const btnReenviar = document.getElementById('btnReenviarCodigo');
    const inputCodigo = document.getElementById('id_codigo');

    // El modal se abre automáticamente al entrar a un módulo protegido
    // (no requiere que el usuario haga clic primero en la tarjeta).
    modal.show();

    function mostrarError(mensaje) {
        alerta.textContent = mensaje;
        alerta.classList.remove('d-none');
    }

    function ocultarError() {
        alerta.classList.add('d-none');
    }

    function csrfHeaders() {
        return { 'X-CSRFToken': obtenerCookieSeguridad('csrftoken') };
    }

    function enviarCodigo() {
        ocultarError();
        btnEnviar.disabled = true;
        btnEnviar.innerHTML = '<span class="spinner-border spinner-border-sm"></span> Enviando...';

        fetch(config.urlEnviar, { method: 'POST', headers: csrfHeaders() })
            .then((resp) => resp.json())
            .then((data) => {
                btnEnviar.disabled = false;
                btnEnviar.innerHTML = '<i class="bi bi-envelope"></i> Enviar código';

                if (!data.ok) {
                    mostrarError(data.mensaje || 'No se pudo enviar el código.');
                    return;
                }
                if (data.ya_autorizado) {
                    window.location.href = config.destino;
                    return;
                }
                pasoEnviar.classList.add('d-none');
                pasoValidar.classList.remove('d-none');
                btnEnviar.classList.add('d-none');
                btnValidar.classList.remove('d-none');
                if (inputCodigo) inputCodigo.focus();
            })
            .catch(() => {
                btnEnviar.disabled = false;
                btnEnviar.innerHTML = '<i class="bi bi-envelope"></i> Enviar código';
                mostrarError('No se pudo enviar el código. Intenta de nuevo.');
            });
    }

    function validarCodigo() {
        ocultarError();
        const codigo = (inputCodigo.value || '').trim();
        if (codigo.length !== 6) {
            mostrarError('Ingresa el código de 6 dígitos.');
            return;
        }

        btnValidar.disabled = true;
        btnValidar.innerHTML = '<span class="spinner-border spinner-border-sm"></span> Validando...';

        fetch(config.urlValidar, {
            method: 'POST',
            headers: Object.assign({ 'Content-Type': 'application/x-www-form-urlencoded' }, csrfHeaders()),
            body: `codigo=${encodeURIComponent(codigo)}`,
        })
            .then((resp) => resp.json())
            .then((data) => {
                if (data.ok) {
                    window.location.href = config.destino;
                    return;
                }
                btnValidar.disabled = false;
                btnValidar.innerHTML = '<i class="bi bi-check-lg"></i> Validar';
                mostrarError(data.mensaje || 'Código incorrecto.');
                inputCodigo.select();
            })
            .catch(() => {
                btnValidar.disabled = false;
                btnValidar.innerHTML = '<i class="bi bi-check-lg"></i> Validar';
                mostrarError('No se pudo validar el código. Intenta de nuevo.');
            });
    }

    btnEnviar.addEventListener('click', enviarCodigo);
    btnReenviar.addEventListener('click', enviarCodigo);
    btnValidar.addEventListener('click', validarCodigo);
    inputCodigo.addEventListener('keydown', function (evento) {
        if (evento.key === 'Enter') {
            evento.preventDefault();
            validarCodigo();
        }
    });
    inputCodigo.addEventListener('input', function () {
        inputCodigo.value = inputCodigo.value.replace(/\D/g, '').slice(0, 6);
    });
});

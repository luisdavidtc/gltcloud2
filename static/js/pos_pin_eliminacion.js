window.iniciarPinEliminacionPOS = function ({form, puedeEliminar, eliminar}) {
    const vista = document.getElementById('posPinEliminacion');
    document.body.append(vista);
    const modal = bootstrap.Modal.getOrCreateInstance(vista);
    const formulario = document.getElementById('posPinFormulario');
    const clave = document.getElementById('posPinClave');
    const descripcion = document.getElementById('posPinDescripcion');
    const error = document.getElementById('posPinError');
    const autorizar = formulario.querySelector('[type=submit]');
    const caja = form.dataset.cajaPin ? Number(form.dataset.cajaPin) : null;
    let pendiente;
    let bloqueo;

    function mostrarError(mensaje) {
        error.hidden = !mensaje;
        error.textContent = mensaje;
    }

    function bloquear(segundos, mensaje) {
        const fin = Date.now() + segundos * 1000;
        clave.disabled = true;
        autorizar.disabled = true;
        const actualizar = () => {
            const restantes = Math.max(0, Math.ceil((fin - Date.now()) / 1000));
            if (restantes) {
                mostrarError(`${mensaje} Intenta de nuevo en ${restantes} s.`);
                return;
            }
            clearInterval(bloqueo);
            clave.disabled = false;
            autorizar.disabled = false;
            mostrarError('');
            if (vista.classList.contains('show')) clave.focus();
        };
        clearInterval(bloqueo);
        bloqueo = setInterval(actualizar, 1000);
        actualizar();
    }

    async function consultar(pin) {
        const respuesta = await fetch(form.dataset.validarPinUrl, {
            method: 'POST',
            headers: {'Content-Type': 'application/json', 'X-CSRFToken': form.elements.csrfmiddlewaretoken.value},
            body: JSON.stringify({caja_id: caja, pin}),
        });
        const datos = await respuesta.json();
        if (!respuesta.ok && !datos.segundos && !datos.sin_pin) throw new Error('Caja no disponible');
        return datos;
    }

    function aplicar(solicitud) {
        if (pendiente !== solicitud || !puedeEliminar()) return;
        eliminar(solicitud.filas);
        pendiente = null;
        modal.hide();
    }

    async function solicitar(filas, boton) {
        if (pendiente || !filas.length || !puedeEliminar()) return;
        const solicitud = {filas, boton};
        pendiente = solicitud;
        try {
            const datos = await consultar(null);
            if (pendiente !== solicitud || !puedeEliminar()) {
                pendiente = null;
                return;
            }
            if (datos.valido) {
                aplicar(solicitud);
                return;
            }
            descripcion.textContent = filas.length > 1
                ? 'Solo el administrador o dueño puede eliminar estos productos.'
                : 'Solo el administrador o dueño puede eliminar este producto.';
            if (datos.segundos) bloquear(datos.segundos, 'Caja bloqueada temporalmente.');
            modal.show(boton);
        } catch {
            pendiente = null;
            window.erpToast('No se pudo comprobar la protección de la caja. Intenta de nuevo.', 'warning');
        }
    }

    clave.addEventListener('input', () => {
        clave.value = clave.value.replace(/[^0-9]/g, '').slice(0, 4);
        mostrarError('');
    });
    formulario.addEventListener('submit', async evento => {
        evento.preventDefault();
        if (!pendiente || autorizar.disabled || !puedeEliminar() || !/^[0-9]{4}$/.test(clave.value)) return;
        const solicitud = pendiente;
        autorizar.disabled = true;
        const pin = clave.value;
        clave.value = '';
        try {
            const datos = await consultar(pin);
            if (pendiente !== solicitud) return;
            if (datos.valido) {
                aplicar(solicitud);
                return;
            }
            if (datos.segundos) {
                bloquear(datos.segundos, 'Clave incorrecta.');
                return;
            }
            mostrarError(datos.sin_pin
                ? 'El dueño debe configurar su PIN en Mi perfil · Seguridad.'
                : 'Clave incorrecta. Inténtalo de nuevo.');
        } catch {
            if (pendiente !== solicitud) return;
            mostrarError('No se pudo verificar la clave. Inténtalo de nuevo.');
        }
        if (pendiente === solicitud) {
            autorizar.disabled = false;
            clave.focus();
        }
    });

    vista.addEventListener('shown.bs.modal', () => {
        if (!clave.disabled) clave.focus();
    });
    let restaurarFoco;
    vista.addEventListener('hide.bs.modal', () => {
        restaurarFoco = pendiente?.boton;
        pendiente = null;
        clave.value = '';
        clearInterval(bloqueo);
        clave.disabled = false;
        autorizar.disabled = false;
        mostrarError('');
    });
    vista.addEventListener('hidden.bs.modal', () => restaurarFoco?.focus());
    return solicitar;
};

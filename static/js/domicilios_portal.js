document.querySelectorAll('[data-paso]').forEach(form => {
    const boton = form.querySelector('button[type=submit]');
    const aviso = form.querySelector('[data-aviso-ubicacion]');
    const latitud = form.elements.latitud;
    const longitud = form.elements.longitud;
    const obligatoria = form.hasAttribute('data-requiere-ubicacion');
    let esperando = false;
    let listo = false;

    form.addEventListener('submit', evento => {
        if (listo) return;
        evento.preventDefault();
        if (esperando) return;
        esperando = true;
        boton.disabled = true;
        aviso.textContent = 'Obteniendo tu ubicación…';
        latitud.value = '';
        longitud.value = '';

        let finalizado = false;
        const terminar = (coords, motivo) => {
            if (finalizado) return;
            finalizado = true;
            esperando = false;
            window.clearTimeout(limite);
            boton.disabled = false;
            if (coords) {
                latitud.value = coords.latitude.toFixed(6);
                longitud.value = coords.longitude.toFixed(6);
                listo = true;
                form.requestSubmit(boton);
            } else if (obligatoria) {
                aviso.textContent = motivo + ' Activa la ubicación del dispositivo y permite el acceso en los ajustes del sitio. Vuelve a pulsar Entregado o reporta una incidencia.';
            } else {
                aviso.textContent = motivo + ' Puedes confirmar este paso sin ubicación.';
                boton.textContent = 'Continuar sin ubicación';
                listo = true;
            }
        };
        const limite = window.setTimeout(() => terminar(null, 'Se agotó el tiempo para obtener la ubicación.'), 10000);
        if (!navigator.geolocation) {
            terminar(null, 'La ubicación no está disponible en este navegador. Abre el portal por HTTPS.');
            return;
        }
        navigator.geolocation.getCurrentPosition(
            ({coords}) => terminar(coords),
            error => terminar(null, error.code === 1 ? 'El navegador denegó el permiso de ubicación.'
                : 'No pudimos obtener la ubicación a tiempo.'),
            {timeout: 10000, maximumAge: 0, enableHighAccuracy: true},
        );
    });
});

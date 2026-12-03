document.addEventListener('DOMContentLoaded', () => {
    const selector = document.getElementById('posResumenCaja');
    const detalle = document.getElementById('posTotalesCaja');
    if (!selector || !detalle) return;
    const medios = detalle.querySelector('[data-medios-caja]');
    const esperado = detalle.querySelector('[data-efectivo-esperado]');
    const error = detalle.querySelector('[data-error]');
    const formato = new Intl.NumberFormat('es-CO', {style: 'currency', currency: 'COP', maximumFractionDigits: 2, minimumFractionDigits: 0});
    let consulta;

    function alinearResumen() {
        const icono = selector.getBoundingClientRect();
        const ancho = document.documentElement.clientWidth;
        const margen = 8;
        const anchoPanel = Math.min(300, ancho - 2 * margen);
        const aLaDerecha = icono.right + margen + anchoPanel <= ancho - margen;
        const x = aLaDerecha ? icono.right + margen :
            Math.max(margen, Math.min(icono.left, ancho - anchoPanel - margen));
        const y = aLaDerecha ? Math.max(margen, icono.top) : icono.bottom + margen;
        detalle.style.setProperty('--pos-caja-resumen-x', x + 'px');
        detalle.style.setProperty('--pos-caja-resumen-y', y + 'px');
    }

    detalle.addEventListener('show.bs.modal', alinearResumen);
    window.addEventListener('resize', () => {
        if (detalle.classList.contains('show')) alinearResumen();
    });

    const formulario = detalle.querySelector('[data-cierre-pos]');
    if (formulario) {
        const modo = formulario.querySelector('[data-modo-conteo]');
        const directo = formulario.querySelector('[data-ingreso-directo]');
        const denominaciones = formulario.querySelector('[data-conteo-denominaciones]');
        const total = formulario.querySelector('[data-total-contado]');
        const campos = [...denominaciones.querySelectorAll('[data-denominacion]')];
        const actualizar = () => {
            const porDenominacion = modo.value === 'denominaciones';
            directo.hidden = porDenominacion;
            directo.querySelector('input').disabled = porDenominacion;
            denominaciones.disabled = !porDenominacion;
            denominaciones.classList.toggle('d-none', !porDenominacion);
            total.classList.toggle('d-none', !porDenominacion);
            const importe = campos.reduce((suma, campo) => suma + Number(campo.dataset.denominacion) * Number(campo.value), 0);
            total.querySelector('output').textContent = formato.format(importe);
        };
        modo.addEventListener('change', actualizar);
        denominaciones.addEventListener('input', actualizar);
        actualizar();
    }

    detalle.addEventListener('shown.bs.modal', async () => {
        consulta?.abort();
        consulta = new AbortController();
        const {signal} = consulta;
        medios.textContent = 'Consultando…';
        esperado.textContent = '—';
        error.textContent = '';
        try {
            const url = new URL(selector.dataset.resumenUrl, location.href);
            url.searchParams.set('detalle', '1');
            const respuesta = await fetch(url, {signal, cache: 'no-store'});
            if (!respuesta.ok || respuesta.redirected) throw new Error();
            const totales = await respuesta.json();
            if (signal.aborted) return;
            esperado.textContent = formato.format(totales.efectivo_esperado);
            medios.textContent = totales.metodos.length ? '' : 'No hay medios de pago activos.';
            for (const metodo of totales.metodos) {
                const fila = document.createElement('div');
                fila.className = 'pos-caja-total';
                const nombre = document.createElement('span');
                nombre.textContent = metodo.nombre;
                const importe = document.createElement('strong');
                importe.textContent = formato.format(metodo.total);
                fila.append(nombre, importe);
                medios.append(fila);
            }
        } catch {
            if (!signal.aborted) {
                error.textContent = 'No se pudieron consultar los totales de caja.';
                medios.textContent = '';
            }
        }
    });
    detalle.addEventListener('hide.bs.modal', () => consulta?.abort());

    try {
        const clave = 'glt:pos:resumen-al-abrir';
        const sesion = sessionStorage.getItem(clave);
        sessionStorage.removeItem(clave);
        if (sesion === selector.dataset.sesion) selector.click();
    } catch {}
});

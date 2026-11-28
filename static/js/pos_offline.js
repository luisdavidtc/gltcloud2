document.addEventListener('DOMContentLoaded', () => {
    const boton = document.getElementById('posModoOffline');
    const pos = document.querySelector('[data-pos-documento="pos"]');
    const electronica = document.querySelector('[data-pos-documento="factura_electronica"]');
    if (!boton || !pos || !electronica) return;
    const deshabilitada = electronica.disabled;
    const clave = 'glt:pos-modo-offline';
    let activo = false;
    try { activo = sessionStorage.getItem(clave) === '1'; } catch {}
    function actualizar() {
        if (activo) pos.click();
        electronica.disabled = activo || deshabilitada;
        electronica.setAttribute('aria-disabled', String(electronica.disabled));
        boton.setAttribute('aria-pressed', String(activo));
        boton.innerHTML = activo
            ? '<i class="bi bi-wifi-off" aria-hidden="true"></i> Offline activo'
            : '<i class="bi bi-wifi-off" aria-hidden="true"></i> Modo offline';
        boton.title = activo ? 'Ventas POS en el servidor local. Emisión electrónica deshabilitada.' : 'Activar ventas POS sin internet';
    }
    boton.addEventListener('click', () => {
        activo = !activo;
        try { sessionStorage.setItem(clave, activo ? '1' : '0'); } catch {}
        actualizar();
    });
    actualizar();
});

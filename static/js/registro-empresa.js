for (const boton of document.querySelectorAll('[data-registro-password]')) {
    const campo = document.getElementById(boton.getAttribute('aria-controls'));
    if (!campo) continue;

    const nombre = boton.getAttribute('aria-label');
    boton.hidden = false;
    boton.addEventListener('click', () => {
        const mostrar = campo.type === 'password';
        campo.type = mostrar ? 'text' : 'password';
        boton.setAttribute('aria-pressed', String(mostrar));
        boton.setAttribute('aria-label', mostrar ? nombre.replace('Mostrar', 'Ocultar') : nombre);
        boton.querySelector('i').className = mostrar ? 'bi bi-eye-slash' : 'bi bi-eye';
    });
}

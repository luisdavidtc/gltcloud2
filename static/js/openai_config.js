(() => {
    const boton = document.getElementById('openaiApiVer');
    const campo = document.getElementById('openaiApiKey');
    boton.addEventListener('click', () => {
        const mostrar = campo.type === 'password';
        campo.type = mostrar ? 'text' : 'password';
        boton.setAttribute('aria-pressed', String(mostrar));
        boton.setAttribute('aria-label', mostrar ? 'Ocultar llave ingresada' : 'Mostrar llave ingresada');
        boton.querySelector('i').className = mostrar ? 'bi bi-eye-slash' : 'bi bi-eye';
    });
})();

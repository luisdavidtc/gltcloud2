const password = document.querySelector('#password');
const toggle = document.querySelector('[aria-controls="password"]');
toggle.hidden = false;
toggle.addEventListener('click', () => {
    const show = password.type === 'password';
    password.type = show ? 'text' : 'password';
    toggle.textContent = show ? 'Ocultar' : 'Mostrar';
    toggle.setAttribute('aria-pressed', String(show));
});

for (const form of document.forms) {
    const submit = form.querySelector('[type="submit"]');
    const original = submit.cloneNode(true);
    form.addEventListener('submit', event => {
        if (submit.disabled) return event.preventDefault();
        submit.disabled = true;
        submit.textContent = 'Ingresando…';
        form.setAttribute('aria-busy', 'true');
    });
    window.addEventListener('pageshow', () => {
        submit.disabled = false;
        submit.replaceChildren(...original.cloneNode(true).childNodes);
        form.removeAttribute('aria-busy');
    });
}

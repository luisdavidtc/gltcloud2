document.querySelectorAll('.alta-inicial form').forEach(form => {
    form.addEventListener('submit', event => {
        if (!event.submitter) return;
        const accion = document.createElement('input');
        accion.type = 'hidden';
        accion.name = event.submitter.name;
        accion.value = event.submitter.value;
        form.append(accion);
        form.querySelectorAll('button').forEach(button => { button.disabled = true; });
    });
});

document.addEventListener('visibilitychange', () => {
    if (document.visibilityState === 'visible') {
        document.querySelectorAll('[data-alta-muestra]').forEach(muestra => {
            muestra.src = muestra.getAttribute('src');
        });
    }
});

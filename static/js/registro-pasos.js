(() => {
    const form = document.querySelector('#registro');
    if (!form) return;
    const steps = [...form.querySelectorAll('[data-step]')];
    const progress = document.querySelector('ol');
    const back = form.querySelector('#back');
    const next = form.querySelector('#next');
    const create = form.querySelector('#create');
    const modules = [...form.querySelectorAll('[name=motivos]')];
    let index = 0;

    function show(position, focus = true) {
        index = position;
        steps.forEach((step, i) => {
            step.hidden = i !== index;
            const item = progress.children[i];
            if (i === index) item.setAttribute('aria-current', 'step');
            else item.removeAttribute('aria-current');
            item.classList.toggle('done', i < index);
        });
        back.hidden = index === 0;
        next.hidden = index === steps.length - 1;
        create.hidden = !next.hidden;
        if (focus) {
            const legend = steps[index].querySelector('legend');
            legend.tabIndex = -1;
            legend.focus();
        }
    }

    function validate(step) {
        if (step.contains(modules[0])) {
            modules[0].setCustomValidity(modules.some(input => input.checked) ? '' : 'Selecciona al menos una necesidad.');
        }
        if (form.elements.confirmacion && step.contains(form.elements.confirmacion)) {
            form.elements.confirmacion.setCustomValidity(form.elements.password.value === form.elements.confirmacion.value
                ? '' : 'Las contraseñas no coinciden.');
        }
        for (const field of step.elements) {
            if (!field.checkValidity()) {
                if (step.hidden) show(steps.indexOf(step));
                field.reportValidity();
                return false;
            }
        }
        return true;
    }

    form.noValidate = true;
    progress.hidden = false;
    show(Math.max(0, steps.findIndex(step => step.querySelector('.errorlist'))), false);
    back.addEventListener('click', () => show(index - 1));
    next.addEventListener('click', () => {
        if (validate(steps[index])) show(index + 1);
    });
    form.addEventListener('submit', event => {
        if (!next.hidden) {
            event.preventDefault();
            next.click();
        } else if (create.disabled || !steps.every(validate)) {
            event.preventDefault();
        } else {
            create.disabled = true;
            create.textContent = 'Creando empresa…';
        }
    });
    window.addEventListener('pageshow', () => {
        create.disabled = false;
        create.textContent = 'Crear mi empresa';
    });
})();

(function () {
    const camposPorFormulario = new Map();

    function separar(texto) {
        const limpio = texto.trim().replace(/^\$\s*/, '').replace(/\s*COP$/i, '').replace(/\./g, '');
        const partes = /^(-?)(\d*)(?:,(\d{0,2}))?$/.exec(limpio);
        if (!partes) return null;
        const [, signo, entero, decimal] = partes;
        return {signo, entero, decimal};
    }

    function mostrar(campo) {
        const partes = separar(campo.value);
        if (!partes) {
            campo.setCustomValidity('Escribe un importe válido con hasta dos decimales separados por coma.');
            return;
        }
        const {signo, entero, decimal} = partes;
        const canonico = normalizar(partes);
        const minimo = campo.getAttribute('min');
        const invalido = !canonico && campo.value.trim() !== '';
        const fueraDeRango = canonico && minimo !== null && Number(canonico) < Number(minimo);
        campo.setCustomValidity(invalido ? 'Escribe un importe válido.'
            : fueraDeRango ? 'El importe debe ser mayor o igual a ' + minimo + ' COP.' : '');

        const inicio = campo.selectionStart;
        const posicion = campo.value.slice(0, inicio).replace(/\./g, '').length;
        const miles = entero.replace(/\B(?=(\d{3})+(?!\d))/g, '.');
        const visible = signo + miles + (decimal === undefined ? '' : ',' + decimal);
        if (campo.value === visible) return;
        campo.value = visible;
        let cursor = 0;
        let caracteres = 0;
        while (cursor < visible.length && caracteres < posicion) {
            if (visible[cursor++] !== '.') caracteres++;
        }
        campo.setSelectionRange(cursor, cursor);
    }

    function normalizar({signo, entero, decimal}) {
        if (!entero && !decimal) return '';
        return signo + (entero || '0') + (decimal ? '.' + decimal : '');
    }

    function completarDecimales(campo) {
        const partes = separar(campo.value);
        if (!partes || !normalizar(partes) || !campo.validity.valid) return;
        const miles = (partes.entero || '0').replace(/\B(?=(\d{3})+(?!\d))/g, '.');
        campo.value = partes.signo + miles + ',' + (partes.decimal || '').padEnd(2, '0');
    }

    for (const campo of document.querySelectorAll('[data-importe-cop]')) {
        const valorInicial = campo.value;
        campo.type = 'text';
        campo.inputMode = 'decimal';
        campo.value = valorInicial.replace('.', ',');
        mostrar(campo);
        if (campo.hasAttribute('data-importe-decimales')) {
            completarDecimales(campo);
            campo.addEventListener('blur', () => completarDecimales(campo));
        }
        campo.addEventListener('input', () => mostrar(campo));
        campo.addEventListener('beforeinput', e => {
            if (e.inputType !== 'insertText' || e.data !== '.') return;
            e.preventDefault();
            campo.setRangeText(',', campo.selectionStart, campo.selectionEnd, 'end');
            mostrar(campo);
        });
        campo.addEventListener('paste', e => {
            const texto = e.clipboardData.getData('text');
            const decimalConPunto = /^-?\d+\.\d{1,2}$/;
            if (!decimalConPunto.test(texto.trim())) return;
            e.preventDefault();
            campo.setRangeText(texto.trim().replace('.', ','), campo.selectionStart, campo.selectionEnd, 'end');
            mostrar(campo);
        });
        campo.addEventListener('keydown', e => {
            const posicion = campo.selectionStart;
            if (posicion !== campo.selectionEnd) return;
            if (e.key === 'Backspace' && campo.value[posicion - 1] === '.') {
                campo.setSelectionRange(posicion - 1, posicion - 1);
            } else if (e.key === 'Delete' && campo.value[posicion] === '.') {
                campo.setSelectionRange(posicion + 1, posicion + 1);
            }
        });
        const formulario = campo.form;
        if (!camposPorFormulario.has(formulario)) camposPorFormulario.set(formulario, []);
        camposPorFormulario.get(formulario).push(campo);
    }

    for (const [formulario, campos] of camposPorFormulario) {
        formulario.addEventListener('formdata', evento => {
            for (const campo of campos) {
                if (campo.disabled) continue;
                const partes = separar(campo.value);
                if (partes) evento.formData.set(campo.name, normalizar(partes));
            }
        });
        formulario.addEventListener('reset', () => {
            setTimeout(() => {
                for (const campo of campos) {
                    campo.value = campo.defaultValue.replace('.', ',');
                    mostrar(campo);
                    if (campo.hasAttribute('data-importe-decimales')) completarDecimales(campo);
                }
            }, 0);
        });
    }
})();

(() => {
    const programa = document.getElementById('id_programa');
    if (programa) {
        const modalidad = document.getElementById('id_modalidad');
        const extras = document.getElementById('id_aplicar');
        function actualizar() {
            const comercial = programa.value === 'comercial';
            modalidad.closest('[data-modalidad]').hidden = !comercial;
            modalidad.disabled = !comercial;
            modalidad.required = comercial;
            if (extras) extras.closest('label').hidden = !comercial;
        }
        programa.addEventListener('change', actualizar);
        actualizar();
    }

    const switches = [...document.querySelectorAll('input[data-modulo]')];
    const gastro = switches.find(item => item.dataset.modulo === 'gastronomia');
    if (gastro) {
        const requeridos = switches.filter(item => ['ventas', 'caja', 'inventario'].includes(item.dataset.modulo));
        function validar() {
            const faltan = gastro.checked && requeridos.some(item => !item.checked);
            gastro.setCustomValidity(faltan ? 'Activa también Ventas, Caja e Inventario.' : '');
        }
        switches.forEach(item => item.addEventListener('change', validar));
        validar();
    }
})();

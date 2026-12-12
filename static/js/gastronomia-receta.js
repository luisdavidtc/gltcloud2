const agregar = document.getElementById('receta-agregar-ingrediente');
const total = document.getElementById('id_form-TOTAL_FORMS');
const maximo = document.getElementById('id_form-MAX_NUM_FORMS');
const plantilla = document.getElementById('receta-ingrediente-nuevo');
const ingredientes = document.getElementById('receta-ingredientes');

agregar.hidden = false;
agregar.disabled = Number(total.value) >= Number(maximo.value);
agregar.addEventListener('click', () => {
    const indice = Number(total.value);
    if (indice >= Number(maximo.value)) return;
    ingredientes.insertAdjacentHTML('beforeend', plantilla.innerHTML.replaceAll('__prefix__', indice));
    total.value = indice + 1;
    agregar.disabled = Number(total.value) >= Number(maximo.value);
    ingredientes.lastElementChild.querySelector('select')?.focus();
});

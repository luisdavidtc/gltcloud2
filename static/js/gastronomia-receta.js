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

const editor = document.getElementById('receta-editor');
const catalogo = JSON.parse(document.getElementById('receta-catalogo').textContent);
const selectorProducto = document.getElementById('id_producto');
const margen = document.getElementById('receta-margen');
const mensaje = document.getElementById('receta-resumen-mensaje');
const camposResumen = new Map(
    [...editor.querySelectorAll('[data-resumen]')].map(campo => [campo.dataset.resumen, campo]),
);
const moneda = new Intl.NumberFormat('es-CO', {
    style: 'currency', currency: /^[A-Z]{3}$/.test(editor.dataset.moneda) ? editor.dataset.moneda : 'COP',
    currencyDisplay: 'narrowSymbol', maximumFractionDigits: 2,
});
const porcentaje = new Intl.NumberFormat('es-CO', {maximumFractionDigits: 2});
const urlResumen = new URL(window.location.href);
urlResumen.searchParams.set('resumen', '1');

let solicitud = null;
let espera = null;

function actualizarDatosProducto() {
    const producto = catalogo[selectorProducto.value];
    document.getElementById('receta-categoria').value = producto?.categoria || '';
    document.getElementById('receta-impuesto').value = producto
        ? `${producto.impuesto}${Number(producto.tasa) ? ' · ' + porcentaje.format(Number(producto.tasa)) + ' %' : ''}`
        : '';
    document.getElementById('receta-unidad').textContent = producto
        ? `Unidad de inventario del producto elaborado: ${producto.unidad}.`
        : 'Usa la unidad de inventario del producto elaborado.';
    document.getElementById('receta-margen-valor').textContent = `${margen.value} %`;
}

function mostrarResumen(datos) {
    for (const [nombre, campo] of camposResumen) {
        const valor = datos?.[nombre];
        campo.textContent = valor == null ? '—' : nombre === 'food_cost'
            ? `${porcentaje.format(Number(valor))} %` : moneda.format(Number(valor));
    }
    document.getElementById('receta-rendimiento').value = datos?.rendimiento
        ? `${porcentaje.format(Number(datos.rendimiento))} %` : '';
    const foodCost = datos?.food_cost != null ? Number(datos.food_cost) : null;
    document.getElementById('receta-food-cost-meta').textContent = foodCost === null
        ? 'Sobre el precio de venta sin impuesto.'
        : foodCost >= 28 && foodCost <= 35 ? 'Dentro de la referencia de 28 a 35 %.'
        : 'Fuera de la referencia de 28 a 35 %.';
    ingredientes.querySelectorAll('[data-ingrediente]').forEach((fila, i) => {
        const linea = datos?.lineas?.[i];
        fila.querySelector('[data-costo-linea]').textContent = linea ? moneda.format(Number(linea.costo)) : '—';
        fila.querySelector('[data-porcentaje-linea]').textContent = linea ? `${porcentaje.format(Number(linea.porcentaje))} %` : '—';
    });
}

async function cargarResumen() {
    if (!selectorProducto.value) {
        mostrarResumen(null);
        mensaje.textContent = 'Selecciona el producto elaborado.';
        return;
    }
    const actual = new AbortController();
    solicitud = actual;
    try {
        const respuesta = await fetch(urlResumen, {
            method: 'POST', body: new FormData(editor), signal: actual.signal,
        });
        const datos = await respuesta.json();
        if (solicitud !== actual) return;
        mostrarResumen(respuesta.ok ? datos : null);
        mensaje.textContent = respuesta.ok ? '' : datos.error || 'No se pudo calcular el resumen.';
    } catch (error) {
        if (error.name === 'AbortError') return;
        mostrarResumen(null);
        mensaje.textContent = 'No se pudo actualizar el resumen de costos.';
    } finally {
        if (solicitud === actual) solicitud = null;
    }
}

function programarResumen() {
    actualizarDatosProducto();
    solicitud?.abort();
    clearTimeout(espera);
    espera = setTimeout(cargarResumen, 240);
}

editor.addEventListener('input', programarResumen);
editor.addEventListener('change', programarResumen);
programarResumen();
